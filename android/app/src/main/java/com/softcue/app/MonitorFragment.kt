package com.softcue.app

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Matrix
import android.graphics.PointF
import android.media.FaceDetector
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.content.ContextCompat
import androidx.fragment.app.Fragment
import androidx.fragment.app.activityViewModels
import androidx.lifecycle.lifecycleScope
import com.softcue.app.databinding.FragmentMonitorBinding
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import java.util.concurrent.Executors
import kotlin.math.abs

class MonitorFragment : Fragment() {
    private var _binding: FragmentMonitorBinding? = null
    private val binding get() = _binding!!
    private val vm: SoftCueViewModel by activityViewModels()
    private lateinit var prefs: SoftCuePrefs
    private val cameraExecutor = Executors.newSingleThreadExecutor()
    private var lastAnalyzedMs = 0L
    private var lastFaceX: Float? = null
    private var lastFaceY: Float? = null

    private val cameraPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            prefs.cameraMonitorEnabled = true
            startCamera()
        } else {
            prefs.cameraMonitorEnabled = false
            binding.cameraMonitorSwitch.isChecked = false
            binding.poseSignalText.text = "Camera permission denied. Timer-only mode stays active."
        }
    }

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentMonitorBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)
        prefs = SoftCuePrefs(requireContext())

        binding.cameraMonitorSwitch.isChecked = prefs.cameraMonitorEnabled
        binding.muteNudgeSwitch.isChecked = prefs.muteNudges
        updateCalibrationLabel()

        when (prefs.thresholdSeconds) {
            20 -> binding.sensGentle.isChecked = true
            6 -> binding.sensStrict.isChecked = true
            else -> binding.sensBalanced.isChecked = true
        }

        binding.sensGentle.setOnClickListener { prefs.thresholdSeconds = 20 }
        binding.sensBalanced.setOnClickListener { prefs.thresholdSeconds = 12 }
        binding.sensStrict.setOnClickListener { prefs.thresholdSeconds = 6 }

        binding.muteNudgeSwitch.setOnCheckedChangeListener { _, checked ->
            prefs.muteNudges = checked
        }

        binding.cameraMonitorSwitch.setOnCheckedChangeListener { _, checked ->
            if (checked) {
                if (ContextCompat.checkSelfPermission(requireContext(), Manifest.permission.CAMERA) ==
                    PackageManager.PERMISSION_GRANTED
                ) {
                    prefs.cameraMonitorEnabled = true
                    startCamera()
                } else {
                    cameraPermissionLauncher.launch(Manifest.permission.CAMERA)
                }
            } else {
                prefs.cameraMonitorEnabled = false
                stopCamera()
                binding.poseSignalText.text = "Camera monitor is off."
            }
        }

        binding.calibrateBtn.setOnClickListener {
            val x = lastFaceX
            val y = lastFaceY
            if (x != null && y != null) {
                prefs.calibratedX = x
                prefs.calibratedY = y
                updateCalibrationLabel()
                binding.poseSignalText.text = "Neutral study posture calibrated locally (coordinates only)."
            } else {
                binding.poseSignalText.text = "Enable camera and look at the screen before calibrating."
            }
        }

        viewLifecycleOwner.lifecycleScope.launch {
            vm.state.collectLatest { s ->
                if (prefs.cameraMonitorEnabled) {
                    binding.poseSignalText.text = s.poseStatus
                }
            }
        }

        if (prefs.cameraMonitorEnabled &&
            ContextCompat.checkSelfPermission(requireContext(), Manifest.permission.CAMERA) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            startCamera()
        }
    }

    private fun updateCalibrationLabel() {
        binding.calibrationStatus.text = if (prefs.hasCalibration()) {
            String.format(
                "Calibration: Saved (%.2f, %.2f) — numeric posture only",
                prefs.calibratedX,
                prefs.calibratedY
            )
        } else {
            "Calibration: Not saved (using center-frame defaults)"
        }
    }

    private fun startCamera() {
        val future = ProcessCameraProvider.getInstance(requireContext())
        future.addListener({
            val provider = future.get()
            val preview = Preview.Builder().build().also {
                it.surfaceProvider = binding.cameraPreview.surfaceProvider
            }
            val analysis = ImageAnalysis.Builder()
                .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                .build()
                .also {
                    it.setAnalyzer(cameraExecutor) { image -> analyzeFrame(image) }
                }

            provider.unbindAll()
            provider.bindToLifecycle(
                viewLifecycleOwner,
                CameraSelector.DEFAULT_FRONT_CAMERA,
                preview,
                analysis
            )
        }, ContextCompat.getMainExecutor(requireContext()))
    }

    private fun stopCamera() {
        val future = ProcessCameraProvider.getInstance(requireContext())
        future.addListener({
            future.get().unbindAll()
        }, ContextCompat.getMainExecutor(requireContext()))
    }

    private fun analyzeFrame(image: ImageProxy) {
        val now = System.currentTimeMillis()
        if (now - lastAnalyzedMs < 1000L) {
            image.close()
            return
        }
        lastAnalyzedMs = now

        try {
            val rawBitmap = image.toBitmap()
            val matrix = Matrix().apply { postRotate(image.imageInfo.rotationDegrees.toFloat()) }
            val rotated = Bitmap.createBitmap(rawBitmap, 0, 0, rawBitmap.width, rawBitmap.height, matrix, true)
            val scaled = Bitmap.createScaledBitmap(rotated, 160, 120, true)
            val rgb565 = scaled.copy(Bitmap.Config.RGB_565, false)

            val faces = arrayOfNulls<FaceDetector.Face>(1)
            val detector = FaceDetector(rgb565.width, rgb565.height, 1)
            val count = detector.findFaces(rgb565, faces)

            if (count > 0 && faces[0] != null) {
                val mid = PointF()
                faces[0]!!.getMidPoint(mid)
                val nx = mid.x / rgb565.width
                val ny = mid.y / rgb565.height
                lastFaceX = nx
                lastFaceY = ny

                val refX = if (prefs.hasCalibration()) prefs.calibratedX else 0.5f
                val refY = if (prefs.hasCalibration()) prefs.calibratedY else 0.5f
                val aligned = abs(nx - refX) <= 0.28f && abs(ny - refY) <= 0.28f
                vm.onPoseSample(present = true, aligned = aligned)
            } else {
                lastFaceX = null
                lastFaceY = null
                vm.onPoseSample(present = false, aligned = false)
            }

            rgb565.recycle()
            scaled.recycle()
            rotated.recycle()
            rawBitmap.recycle()
        } catch (_: Exception) {
            // Keep camera analysis resilient on unsupported frame formats.
        } finally {
            image.close()
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }

    override fun onDestroy() {
        super.onDestroy()
        cameraExecutor.shutdown()
    }
}
