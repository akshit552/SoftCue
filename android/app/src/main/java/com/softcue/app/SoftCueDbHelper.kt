package com.softcue.app

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

data class StudySessionRecord(
    val id: Long,
    val goal: String,
    val startedAtMs: Long,
    val studySeconds: Long,
    val distractedSeconds: Long,
    val breakSeconds: Long,
    val completedRounds: Int,
    val status: String
)

/** Local SQLite storage for study session history on this device. */
class SoftCueDbHelper(context: Context) :
    SQLiteOpenHelper(context, "softcue.db", null, 1) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal TEXT NOT NULL,
                started_at_ms INTEGER NOT NULL,
                study_seconds INTEGER NOT NULL,
                distracted_seconds INTEGER NOT NULL,
                break_seconds INTEGER NOT NULL,
                completed_rounds INTEGER NOT NULL,
                status TEXT NOT NULL
            )
            """.trimIndent()
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    fun insertSession(
        goal: String,
        startedAtMs: Long,
        studySeconds: Long,
        distractedSeconds: Long,
        breakSeconds: Long,
        completedRounds: Int,
        status: String
    ) {
        val values = ContentValues().apply {
            put("goal", goal)
            put("started_at_ms", startedAtMs)
            put("study_seconds", studySeconds)
            put("distracted_seconds", distractedSeconds)
            put("break_seconds", breakSeconds)
            put("completed_rounds", completedRounds)
            put("status", status)
        }
        writableDatabase.insert("sessions", null, values)
    }

    fun querySince(sinceMs: Long): List<StudySessionRecord> {
        val rows = mutableListOf<StudySessionRecord>()
        val cursor = readableDatabase.rawQuery(
            "SELECT id, goal, started_at_ms, study_seconds, distracted_seconds, break_seconds, completed_rounds, status " +
                "FROM sessions WHERE started_at_ms >= ? ORDER BY started_at_ms DESC",
            arrayOf(sinceMs.toString())
        )
        cursor.use {
            while (it.moveToNext()) {
                rows.add(
                    StudySessionRecord(
                        id = it.getLong(0),
                        goal = it.getString(1),
                        startedAtMs = it.getLong(2),
                        studySeconds = it.getLong(3),
                        distractedSeconds = it.getLong(4),
                        breakSeconds = it.getLong(5),
                        completedRounds = it.getInt(6),
                        status = it.getString(7)
                    )
                )
            }
        }
        return rows
    }

    fun clearAll() {
        writableDatabase.delete("sessions", null, null)
    }
}
