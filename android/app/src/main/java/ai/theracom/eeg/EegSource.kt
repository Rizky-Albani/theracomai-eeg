package ai.theracom.eeg

import kotlinx.coroutines.flow.Flow

data class EegChunk(
    val sampleRateHz: Int,
    val channelNames: List<String>,
    val channels: List<DoubleArray>,
)

interface EegSource {
    val label: String
    fun stream(): Flow<EegChunk>
    suspend fun close()
}
