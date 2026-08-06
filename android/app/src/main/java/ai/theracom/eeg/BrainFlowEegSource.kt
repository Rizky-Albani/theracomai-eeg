package ai.theracom.eeg

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.withContext
import java.lang.reflect.Array

/** Reflection keeps synthetic builds usable until the official BrainFlow AAR is installed. */
class BrainFlowEegSource(private val athena: Boolean) : EegSource {
    override val label = if (athena) "Muse S Athena" else "Muse S"
    private var board: Any? = null
    private var boardClass: Class<*>? = null
    private var running = false

    override fun stream(): Flow<EegChunk> = flow {
        val shimClass = requireBrainFlow()
        val paramsClass = Class.forName("brainflow.BrainFlowInputParams")
        val params = paramsClass.getDeclaredConstructor().newInstance()
        paramsClass.getField("timeout").setInt(params, 15)
        val boardId = boardId(if (athena) "MUSE_S_ATHENA_BOARD" else "MUSE_S_BOARD")
        val instance = shimClass.getConstructor(Int::class.javaPrimitiveType, paramsClass)
            .newInstance(boardId, params)
        board = instance
        boardClass = shimClass
        withContext(Dispatchers.IO) {
            shimClass.getMethod("prepare_session").invoke(instance)
            shimClass.getMethod("start_stream").invoke(instance)
        }
        running = true
        val rate = staticInt(shimClass, "get_sampling_rate", boardId)
        val eegRows = staticInts(shimClass, "get_eeg_channels", boardId)
        while (running) {
            delay(62)
            val matrix = withContext(Dispatchers.IO) {
                shimClass.getMethod("get_board_data").invoke(instance)
            }
            val rowCount = Array.getLength(matrix)
            if (rowCount == 0) continue
            val channelData = eegRows.map { row -> Array.get(matrix, row) as DoubleArray }
            if (channelData.firstOrNull()?.isNotEmpty() == true) {
                emit(EegChunk(rate, listOf("TP9", "AF7", "AF8", "TP10"), channelData))
            }
        }
    }

    private fun requireBrainFlow(): Class<*> = try {
        Class.forName("brainflow.BoardShim")
    } catch (_: ClassNotFoundException) {
        error("BrainFlow belum terpasang. Salin brainflow-android.aar ke app/libs lalu rebuild.")
    }

    private fun boardId(name: String): Int {
        val enumClass = Class.forName("brainflow.BoardIds") as Class<out Enum<*>>
        val item = java.lang.Enum.valueOf(enumClass, name)
        return item.javaClass.getMethod("get_code").invoke(item) as Int
    }

    private fun staticInt(type: Class<*>, method: String, boardId: Int) =
        type.getMethod(method, Int::class.javaPrimitiveType).invoke(null, boardId) as Int

    private fun staticInts(type: Class<*>, method: String, boardId: Int) =
        type.getMethod(method, Int::class.javaPrimitiveType).invoke(null, boardId) as IntArray

    override suspend fun close() {
        running = false
        val instance = board ?: return
        val type = boardClass ?: return
        withContext(Dispatchers.IO) {
            runCatching { type.getMethod("stop_stream").invoke(instance) }
            runCatching { type.getMethod("release_session").invoke(instance) }
        }
        board = null
    }
}
