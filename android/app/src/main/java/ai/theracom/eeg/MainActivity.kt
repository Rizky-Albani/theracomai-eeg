package ai.theracom.eeg

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Bundle
import android.view.ViewGroup
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

class MainActivity : AppCompatActivity() {
    private var streamJob: Job? = null
    private var source: EegSource? = null
    private lateinit var status: TextView
    private lateinit var waveform: WaveformView
    private lateinit var sourcePicker: Spinner
    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { if (it.values.all { granted -> granted }) startSelected() else showStatus("Izin Bluetooth ditolak", true) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 40, 32, 24)
            setBackgroundColor(Color.rgb(7, 17, 31))
        }
        val title = TextView(this).apply { text = "TheraComAI · Live EEG"; textSize = 24f; setTextColor(Color.WHITE) }
        status = TextView(this).apply { text = "Siap"; setTextColor(0xFF94A3B8.toInt()); setPadding(0, 12, 0, 12) }
        sourcePicker = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item,
                listOf("Synthetic", "Muse S", "Muse S Athena"))
        }
        val controls = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        controls.addView(Button(this).apply { text = "Mulai"; setOnClickListener { requestThenStart() } }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        controls.addView(Button(this).apply { text = "Berhenti"; setOnClickListener { stopStream() } }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        waveform = WaveformView(this)
        root.addView(title); root.addView(status); root.addView(sourcePicker); root.addView(controls)
        root.addView(waveform, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
    }

    private fun requestThenStart() {
        if (sourcePicker.selectedItemPosition == 0) return startSelected()
        val permissions = arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        if (permissions.all { checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }) startSelected()
        else permissionLauncher.launch(permissions)
    }

    private fun startSelected() {
        stopStream()
        source = when (sourcePicker.selectedItemPosition) {
            1 -> BrainFlowEegSource(false)
            2 -> BrainFlowEegSource(true)
            else -> SyntheticEegSource()
        }
        showStatus("Menghubungkan ${source!!.label}…")
        streamJob = lifecycleScope.launch {
            runCatching {
                source!!.stream().collect { chunk ->
                    waveform.append(chunk)
                    showStatus("Live · ${chunk.sampleRateHz} Hz · ${chunk.channelNames.joinToString()}")
                }
            }.onFailure { showStatus(it.cause?.message ?: it.message ?: "Koneksi gagal", true) }
        }
    }

    private fun stopStream() {
        streamJob?.cancel(); streamJob = null
        lifecycleScope.launch { source?.close(); source = null }
        showStatus("Berhenti")
    }

    private fun showStatus(message: String, error: Boolean = false) {
        status.text = message
        status.setTextColor(if (error) 0xFFF87171.toInt() else 0xFF94A3B8.toInt())
    }

    override fun onDestroy() { stopStream(); super.onDestroy() }
}
