package com.softcue.app

import android.content.Context

class SoftCuePrefs(context: Context) {
    private val prefs = context.getSharedPreferences("softcue_prefs", Context.MODE_PRIVATE)

    var goal: String
        get() = prefs.getString("goal", "") ?: ""
        set(value) = prefs.edit().putString("goal", value).apply()

    var focusMinutes: Int
        get() = prefs.getInt("focus_minutes", 25)
        set(value) = prefs.edit().putInt("focus_minutes", value).apply()

    var breakMinutes: Int
        get() = prefs.getInt("break_minutes", 5)
        set(value) = prefs.edit().putInt("break_minutes", value).apply()

    var totalRounds: Int
        get() = prefs.getInt("total_rounds", 4)
        set(value) = prefs.edit().putInt("total_rounds", value).apply()

    var thresholdSeconds: Int
        get() = prefs.getInt("threshold_seconds", 12)
        set(value) = prefs.edit().putInt("threshold_seconds", value).apply()

    var muteNudges: Boolean
        get() = prefs.getBoolean("mute_nudges", false)
        set(value) = prefs.edit().putBoolean("mute_nudges", value).apply()

    var cameraMonitorEnabled: Boolean
        get() = prefs.getBoolean("camera_monitor_enabled", false)
        set(value) = prefs.edit().putBoolean("camera_monitor_enabled", value).apply()

    var calibratedX: Float
        get() = prefs.getFloat("calib_x", -1f)
        set(value) = prefs.edit().putFloat("calib_x", value).apply()

    var calibratedY: Float
        get() = prefs.getFloat("calib_y", -1f)
        set(value) = prefs.edit().putFloat("calib_y", value).apply()

    fun hasCalibration(): Boolean = calibratedX >= 0f && calibratedY >= 0f
}
