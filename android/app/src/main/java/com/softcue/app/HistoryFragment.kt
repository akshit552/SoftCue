package com.softcue.app

import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.fragment.app.Fragment
import androidx.fragment.app.activityViewModels
import com.softcue.app.databinding.FragmentHistoryBinding
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

class HistoryFragment : Fragment() {
    private var _binding: FragmentHistoryBinding? = null
    private val binding get() = _binding!!
    private val vm: SoftCueViewModel by activityViewModels()

    override fun onCreateView(
        inflater: LayoutInflater,
        container: ViewGroup?,
        savedInstanceState: Bundle?
    ): View {
        _binding = FragmentHistoryBinding.inflate(inflater, container, false)
        return binding.root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        super.onViewCreated(view, savedInstanceState)
        binding.rangeToday.setOnClickListener { refresh(todayStartMs()) }
        binding.rangeWeek.setOnClickListener { refresh(System.currentTimeMillis() - 7L * 86_400_000L) }
        binding.rangeAll.setOnClickListener { refresh(0L) }
        binding.clearHistoryBtn.setOnClickListener {
            vm.db.clearAll()
            refresh(0L)
        }
        refresh(todayStartMs())
    }

    override fun onResume() {
        super.onResume()
        val since = when {
            binding.rangeToday.isChecked -> todayStartMs()
            binding.rangeWeek.isChecked -> System.currentTimeMillis() - 7L * 86_400_000L
            else -> 0L
        }
        refresh(since)
    }

    private fun refresh(sinceMs: Long) {
        val records = vm.db.querySince(sinceMs)
        if (records.isEmpty()) {
            binding.summaryText.text = "No tracked sessions in this period."
            binding.sessionsListText.text = "Completed and ended sessions appear here."
            return
        }

        val totalStudy = records.sumOf { it.studySeconds }
        val totalDistracted = records.sumOf { it.distractedSeconds }
        val totalRounds = records.sumOf { it.completedRounds }
        val focusPct = if (totalStudy > 0) {
            (((totalStudy - totalDistracted).coerceAtLeast(0L) * 100L) / totalStudy).toInt()
        } else {
            100
        }

        binding.summaryText.text =
            "Sessions: ${records.size}\n" +
                "Studied: ${formatDuration(totalStudy)}\n" +
                "Sustained Distraction: ${formatDuration(totalDistracted)}\n" +
                "Focus Score: $focusPct% · Rounds: $totalRounds"

        val fmt = SimpleDateFormat("MMM d, HH:mm", Locale.getDefault())
        binding.sessionsListText.text = records.take(15).joinToString("\n\n") { rec ->
            val date = fmt.format(Date(rec.startedAtMs))
            "${rec.goal} (${rec.status})\n$date · ${formatDuration(rec.studySeconds)} · ${rec.completedRounds} rounds"
        }
    }

    private fun todayStartMs(): Long {
        return Calendar.getInstance().apply {
            set(Calendar.HOUR_OF_DAY, 0)
            set(Calendar.MINUTE, 0)
            set(Calendar.SECOND, 0)
            set(Calendar.MILLISECOND, 0)
        }.timeInMillis
    }

    private fun formatDuration(seconds: Long): String {
        val mins = seconds / 60
        val secs = seconds % 60
        return if (mins > 0) "${mins}m ${secs}s" else "${secs}s"
    }

    override fun onDestroyView() {
        super.onDestroyView()
        _binding = null
    }
}
