package com.softcue.app

import android.Manifest
import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

enum class SessionPhase { READY, FOCUS, BREAK }

data class StudyUiState(
    val goal: String = "",
    val focusMinutes: Int = 25,
    val breakMinutes: Int = 5,
    val totalRounds: Int = 4,
    val currentRound: Int = 1,
    val phase: SessionPhase = SessionPhase.READY,
    val remainingSeconds: Int = 25 * 60,
    val phaseTotalSeconds: Int = 25 * 60,
    val running: Boolean = false,
    val paused: Boolean = false,
    val bannerMessage: String = "Ready when you are. Press Start to begin focusing.",
    val poseStatus: String = "Camera monitor is off."
)

/** Coordinates Pomodoro countdowns, local cue checks, gentle nudges, and SQLite history. */
class SoftCueViewModel(application: Application) : AndroidViewModel(application) {
    private val prefs = SoftCuePrefs(application)
    val db = SoftCueDbHelper(application)

    private val _state = MutableStateFlow(
        StudyUiState(
            goal = prefs.goal,
            focusMinutes = prefs.focusMinutes,
            breakMinutes = prefs.breakMinutes,
            totalRounds = prefs.totalRounds,
            remainingSeconds = prefs.focusMinutes * 60,
            phaseTotalSeconds = prefs.focusMinutes * 60
        )
    )
    val state: StateFlow<StudyUiState> = _state.asStateFlow()

    private var timerJob: Job? = null
    private var sessionStartedMs: Long = 0L
    private var studySecondsAccum: Long = 0L
    private var breakSecondsAccum: Long = 0L
    private var distractedSecondsAccum: Long = 0L
    private var completedRoundsAccum: Int = 0

    private var distractionStreakSec: Int = 0
    private var lastNudgeAtMs: Long = 0L

    init {
        ensureNotificationChannel()
    }

    fun updateGoal(goal: String) {
        prefs.goal = goal
        _state.value = _state.value.copy(goal = goal)
    }

    fun applyPreset(focusMin: Int, breakMin: Int) {
        prefs.focusMinutes = focusMin
        prefs.breakMinutes = breakMin
        if (!_state.value.running) {
            _state.value = _state.value.copy(
                focusMinutes = focusMin,
                breakMinutes = breakMin,
                remainingSeconds = focusMin * 60,
                phaseTotalSeconds = focusMin * 60
            )
        }
    }

    fun toggleStartPause() {
        val current = _state.value
        if (!current.running) {
            startNewSession()
        } else if (current.paused) {
            _state.value = current.copy(
                paused = false,
                bannerMessage = "Session resumed. Stay steady!"
            )
            startTicker()
        } else {
            timerJob?.cancel()
            _state.value = current.copy(
                paused = true,
                bannerMessage = "Session paused. Distraction cues are suspended."
            )
        }
    }

    fun skipBreak() {
        val current = _state.value
        if (!current.running || current.phase != SessionPhase.BREAK) return
        moveToNextFocusRound(current)
    }

    fun endSession(completed: Boolean = false) {
        timerJob?.cancel()
        val current = _state.value
        if (current.running && sessionStartedMs > 0L) {
            db.insertSession(
                goal = current.goal.ifBlank { "Focused study" },
                startedAtMs = sessionStartedMs,
                studySeconds = studySecondsAccum,
                distractedSeconds = distractedSecondsAccum,
                breakSeconds = breakSecondsAccum,
                completedRounds = completedRoundsAccum,
                status = if (completed) "Completed" else "Ended"
            )
        }
        distractionStreakSec = 0
        _state.value = current.copy(
            phase = SessionPhase.READY,
            currentRound = 1,
            remainingSeconds = current.focusMinutes * 60,
            phaseTotalSeconds = current.focusMinutes * 60,
            running = false,
            paused = false,
            bannerMessage = if (completed) {
                "Great work! Session saved to local history."
            } else {
                "Session ended and saved locally."
            }
        )
    }

    fun onPoseSample(present: Boolean, aligned: Boolean) {
        val current = _state.value
        val statusText = when {
            !present -> "No face detected in frame"
            !aligned -> "Looking away from calibrated study posture"
            else -> "Focused on study posture"
        }
        if (!current.running || current.paused || current.phase != SessionPhase.FOCUS) {
            distractionStreakSec = 0
            _state.value = current.copy(poseStatus = statusText)
            return
        }

        if (present && aligned) {
            distractionStreakSec = 0
            _state.value = current.copy(poseStatus = statusText)
            return
        }

        distractionStreakSec += 1
        val threshold = prefs.thresholdSeconds
        if (distractionStreakSec >= threshold) {
            distractedSecondsAccum += 1
            val now = System.currentTimeMillis()
            if (now - lastNudgeAtMs >= 90_000L) {
                lastNudgeAtMs = now
                val cueMsg = if (!present) {
                    "Stepped away from desk — gently checking in."
                } else {
                    "Attention drifted from your study zone — take a breath and refocus."
                }
                _state.value = current.copy(poseStatus = statusText, bannerMessage = cueMsg)
                sendGentleNotification("SoftCue Check-In", cueMsg)
                return
            }
        }
        _state.value = current.copy(poseStatus = statusText)
    }

    private fun startNewSession() {
        val current = _state.value
        sessionStartedMs = System.currentTimeMillis()
        studySecondsAccum = 0L
        breakSecondsAccum = 0L
        distractedSecondsAccum = 0L
        completedRoundsAccum = 0
        distractionStreakSec = 0
        val total = current.focusMinutes * 60
        _state.value = current.copy(
            phase = SessionPhase.FOCUS,
            currentRound = 1,
            remainingSeconds = total,
            phaseTotalSeconds = total,
            running = true,
            paused = false,
            bannerMessage = "Focus round 1 active. Local cues stay on this device."
        )
        startTicker()
    }

    private fun startTicker() {
        timerJob?.cancel()
        timerJob = viewModelScope.launch {
            while (true) {
                delay(1000L)
                val current = _state.value
                if (!current.running || current.paused) break

                when (current.phase) {
                    SessionPhase.FOCUS -> studySecondsAccum += 1
                    SessionPhase.BREAK -> breakSecondsAccum += 1
                    SessionPhase.READY -> Unit
                }

                val nextRemaining = current.remainingSeconds - 1
                if (nextRemaining > 0) {
                    _state.value = current.copy(remainingSeconds = nextRemaining)
                } else {
                    onPhaseComplete(current)
                }
            }
        }
    }

    private fun onPhaseComplete(current: StudyUiState) {
        if (current.phase == SessionPhase.FOCUS) {
            completedRoundsAccum += 1
            if (current.currentRound >= current.totalRounds) {
                sendGentleNotification("SoftCue", "All study rounds complete!")
                endSession(completed = true)
            } else {
                val breakSec = current.breakMinutes * 60
                distractionStreakSec = 0
                _state.value = current.copy(
                    phase = SessionPhase.BREAK,
                    remainingSeconds = breakSec,
                    phaseTotalSeconds = breakSec,
                    bannerMessage = "Time for a ${current.breakMinutes}-minute break."
                )
                sendGentleNotification("Break Time", "Focus round complete. Take a short break.")
            }
        } else if (current.phase == SessionPhase.BREAK) {
            moveToNextFocusRound(current)
        }
    }

    private fun moveToNextFocusRound(current: StudyUiState) {
        val nextRound = current.currentRound + 1
        val focusSec = current.focusMinutes * 60
        distractionStreakSec = 0
        _state.value = current.copy(
            phase = SessionPhase.FOCUS,
            currentRound = nextRound,
            remainingSeconds = focusSec,
            phaseTotalSeconds = focusSec,
            bannerMessage = "Focus round $nextRound started."
        )
        sendGentleNotification("Back to Study", "Starting focus round $nextRound.")
    }

    private fun ensureNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "SoftCue Gentle Nudges",
                NotificationManager.IMPORTANCE_DEFAULT
            ).apply {
                description = "Gentle focus check-ins and Pomodoro phase reminders"
            }
            val manager = getApplication<Application>().getSystemService(NotificationManager::class.java)
            manager?.createNotificationChannel(channel)
        }
    }

    private fun sendGentleNotification(title: String, body: String) {
        if (prefs.muteNudges) return
        val ctx = getApplication<Application>()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        val notification = NotificationCompat.Builder(ctx, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_study)
            .setContentTitle(title)
            .setContentText(body)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(ctx).notify(1001, notification)
    }

    companion object {
        private const val CHANNEL_ID = "softcue_nudges"
    }
}
