package ai.theracom.eeg

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.view.View
import kotlin.math.max

class WaveformView(context: Context) : View(context) {
    private val capacity = 512
    private val buffers = List(4) { ArrayDeque<Double>(capacity) }
    private val colors = intArrayOf(0xFF38BDF8.toInt(), 0xFF4ADE80.toInt(), 0xFFFBBF24.toInt(), 0xFFF472B6.toInt())
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { strokeWidth = 2f; style = Paint.Style.STROKE }

    fun append(chunk: EegChunk) {
        chunk.channels.take(4).forEachIndexed { channel, values ->
            values.forEach { value ->
                if (buffers[channel].size == capacity) buffers[channel].removeFirst()
                buffers[channel].addLast(value)
            }
        }
        postInvalidateOnAnimation()
    }

    override fun onDraw(canvas: Canvas) {
        canvas.drawColor(Color.rgb(7, 17, 31))
        val bandHeight = height / 4f
        buffers.forEachIndexed { channel, buffer ->
            paint.color = colors[channel]
            val center = bandHeight * (channel + .5f)
            val peak = max(40.0, buffer.maxOfOrNull { kotlin.math.abs(it) } ?: 40.0)
            var previousX = 0f
            var previousY = center
            buffer.forEachIndexed { index, value ->
                val x = index * width / (capacity - 1f)
                val y = center - (value / peak * bandHeight * .4).toFloat()
                if (index > 0) canvas.drawLine(previousX, previousY, x, y, paint)
                previousX = x; previousY = y
            }
        }
    }
}
