package com.softcue.app

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.util.AttributeSet
import android.view.View
import kotlin.math.min

/** Circular study timer ring displaying remaining time and active phase color. */
class DonutProgressView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    private val trackPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 26f
        strokeCap = Paint.Cap.ROUND
        color = Color.argb(180, 46, 60, 96)
    }

    private val progressPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 26f
        strokeCap = Paint.Cap.ROUND
        color = Color.parseColor("#8FA8FF")
    }

    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#EDF1FB")
        textSize = 92f
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
    }

    private val arcRect = RectF()
    private var progressFraction: Float = 1f
    private var timeText: String = "25:00"

    fun setState(fraction: Float, label: String, phase: SessionPhase) {
        progressFraction = fraction.coerceIn(0f, 1f)
        timeText = label
        progressPaint.color = when (phase) {
            SessionPhase.FOCUS -> Color.parseColor("#7AD8B6")
            SessionPhase.BREAK -> Color.parseColor("#F5A65B")
            SessionPhase.READY -> Color.parseColor("#8FA8FF")
        }
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val side = min(width, height) - 40f
        if (side <= 0f) return
        val left = (width - side) / 2f
        val top = (height - side) / 2f
        arcRect.set(left, top, left + side, top + side)

        canvas.drawArc(arcRect, 0f, 360f, false, trackPaint)
        val sweep = -360f * progressFraction
        if (sweep != 0f) {
            canvas.drawArc(arcRect, -90f, sweep, false, progressPaint)
        }

        val yPos = height / 2f - (textPaint.descent() + textPaint.ascent()) / 2f
        canvas.drawText(timeText, width / 2f, yPos, textPaint)
    }
}
