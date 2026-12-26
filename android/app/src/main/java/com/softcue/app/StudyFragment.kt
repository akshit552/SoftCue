package com.softcue.app

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.core.widget.doAfterTextChanged
import androidx.fragment.app.Fragment
import androidx.fragment.app.activityViewModels
import androidx.lifecycle.lifecycleScope
import com.softcue.app.databinding.FragmentStudyBinding
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch

class StudyFragment : Fragment() {
    private var _binding: FragmentStudyBinding? = null
    private val binding get() = _binding!!
    private val vm: SoftCueViewModel by activityViewModels()

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentStudyBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)

        binding.goalInput.setText(vm.state.value.goal)
        binding.goalInput.doAfterTextChanged { text ->
            vm.updateGoal(text?.toString().orEmpty())
        }

        binding.chipQuick.setOnClickListener { vm.applyPreset(15, 3) }
        binding.chipClassic.setOnClickListener { vm.applyPreset(25, 5) }
        binding.chipDeep.setOnClickListener { vm.applyPreset(50, 10) }

        binding.startPauseBtn.setOnClickListener { vm.toggleStartPause() }
        binding.skipBreakBtn.setOnClickListener { vm.skipBreak() }
        binding.stopBtn.setOnClickListener { vm.endSession(completed = false) }

        viewLifecycleOwner.lifecycleScope.launch {
            vm.state.collectLatest { s ->
                val mins = s.remainingSeconds / 60
                val secs = s.remainingSeconds % 60
                val formatted = String.format("%02d:%02d", mins, secs)
                val fraction = if (s.phaseTotalSeconds > 0) {
                    s.remainingSeconds.toFloat() / s.phaseTotalSeconds.toFloat()
                } else {
                    1f
                }
                binding.donutProgress.setState(fraction, formatted, s.phase)
                binding.phaseBadge.text = s.phase.name
                binding.roundText.text = "Round ${s.currentRound} of ${s.totalRounds}"
                binding.nudgeBanner.text = s.bannerMessage

                binding.startPauseBtn.text = when {
                    !s.running -> "Start"
                    s.paused -> "Resume"
                    else -> "Pause"
                }
                binding.stopBtn.isEnabled = s.running
                binding.skipBreakBtn.visibility =
                    if (s.running && s.phase == SessionPhase.BREAK) View.VISIBLE else View.GONE
            }
        }
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
