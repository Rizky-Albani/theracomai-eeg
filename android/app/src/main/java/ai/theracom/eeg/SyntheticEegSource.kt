package ai.theracom.eeg

import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlin.math.PI
import kotlin.math.sin
import kotlin.random.Random

class SyntheticEegSource : EegSource {
    override val label = "Synthetic"
    private var sampleIndex = 0L
    private var running = true

    override fun stream(): Flow<EegChunk> = flow {
        running = true
        val rate = 256
        val chunkSize = 16
        while (running) {
            val channels = List(4) { channel ->
                DoubleArray(chunkSize) { offset ->
                    val t = (sampleIndex + offset) / rate.toDouble()
                    22 * sin(2 * PI * (8 + channel) * t) +
                        7 * sin(2 * PI * 18 * t) + Random.nextDouble(-2.0, 2.0)
                }
            }
            sampleIndex += chunkSize
            emit(EegChunk(rate, listOf("TP9", "AF7", "AF8", "TP10"), channels))
            delay((chunkSize * 1000L) / rate)
        }
    }

    override suspend fun close() { running = false }
}
