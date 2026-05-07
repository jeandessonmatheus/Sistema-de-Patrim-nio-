package com.planet.patrimonio.mobile.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.webkit.CookieManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.planet.patrimonio.mobile.MainActivity
import com.planet.patrimonio.mobile.R
import com.planet.patrimonio.mobile.data.AtivoDetail
import com.planet.patrimonio.mobile.data.AtivoDetailResult
import com.planet.patrimonio.mobile.data.AtivosRepository
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Locale

class AtivoDetailActivity : AppCompatActivity() {
    private lateinit var repository: AtivosRepository
    private lateinit var baseUrl: String
    private var ativoId: Int = 0
    private var currentDetail: AtivoDetail? = null

    private lateinit var progress: ProgressBar
    private lateinit var tvTitle: TextView
    private lateinit var tvResumo: TextView
    private lateinit var tvHistorico: TextView
    private lateinit var tvTransferencias: TextView
    private lateinit var tvState: TextView
    private lateinit var btnRetry: Button
    private lateinit var scroll: ScrollView
    private lateinit var actions: LinearLayout

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_ativo_detail)

        repository = AtivosRepository(applicationContext)
        baseUrl = intent.getStringExtra(EXTRA_BASE_URL).orEmpty()
        ativoId = intent.getIntExtra(EXTRA_ATIVO_ID, 0)

        if (baseUrl.isBlank() || ativoId <= 0) {
            Toast.makeText(this, "Parametros invalidos para detalhe do ativo.", Toast.LENGTH_LONG).show()
            finish()
            return
        }

        progress = findViewById(R.id.progressAtivoDetail)
        tvTitle = findViewById(R.id.tvAtivoDetailTitle)
        tvResumo = findViewById(R.id.tvAtivoResumo)
        tvHistorico = findViewById(R.id.tvAtivoHistorico)
        tvTransferencias = findViewById(R.id.tvAtivoTransferencias)
        tvState = findViewById(R.id.tvStateAtivoDetail)
        btnRetry = findViewById(R.id.btnRetryAtivoDetail)
        scroll = findViewById(R.id.scrollAtivoDetail)
        actions = findViewById(R.id.layoutAtivoActions)

        findViewById<Button>(R.id.btnAtivoOpenWeb).setOnClickListener { openWebView() }
        findViewById<Button>(R.id.btnAtivoShare).setOnClickListener { shareDetail() }
        findViewById<Button>(R.id.btnAtivoCopyId).setOnClickListener { copyId() }
        btnRetry.setOnClickListener { loadDetail() }

        loadDetail()
    }

    private fun loadDetail() {
        val cookieValue = CookieManager.getInstance().getCookie(baseUrl)
        showLoadingState()
        lifecycleScope.launch {
            val result = withContext(Dispatchers.IO) {
                repository.fetchDetail(baseUrl, cookieValue, ativoId)
            }

            when (result) {
                is AtivoDetailResult.Success -> {
                    render(result.detail)
                    showContentState()
                }
                AtivoDetailResult.Unauthorized -> {
                    Toast.makeText(this@AtivoDetailActivity, "Sessao expirada.", Toast.LENGTH_LONG).show()
                    finish()
                }
                AtivoDetailResult.NotFound -> {
                    Toast.makeText(this@AtivoDetailActivity, "Ativo nao encontrado.", Toast.LENGTH_LONG).show()
                    finish()
                }
                AtivoDetailResult.Error -> {
                    showErrorState(getString(R.string.state_error_generic))
                }
            }
        }
    }

    private fun render(detail: AtivoDetail) {
        currentDetail = detail
        tvTitle.text = "${detail.nome} (#${detail.id})"
        tvResumo.text = buildString {
            appendLine("Patrimonio: ${detail.numeroPatrimonio}")
            appendLine("Status: ${detail.status}")
            appendLine("Marca/Modelo: ${(detail.marca ?: "-")} / ${(detail.modelo ?: "-")}")
            appendLine("Categoria: ${detail.categoria ?: "-"}")
            appendLine("Setor: ${detail.setor ?: "-"}")
            append("Observacoes: ${detail.observacoes ?: "-"}")
        }

        tvHistorico.text = if (detail.historico.isEmpty()) {
            "Sem historico recente."
        } else {
            detail.historico.joinToString("\n\n") { h ->
                "• ${h.acao} | ${h.usuario ?: "-"}\n${formatTimestamp(h.timestamp)}"
            }
        }

        tvTransferencias.text = if (detail.transferencias.isEmpty()) {
            "Sem transferencias recentes."
        } else {
            detail.transferencias.joinToString("\n\n") { t ->
                "• ${t.status} | ${t.setorOrigem ?: "-"} -> ${t.setorDestino ?: "-"}\n${formatTimestamp(t.createdAt)}"
            }
        }
    }

    private fun openWebView() {
        val intent = Intent(this, MainActivity::class.java).apply {
            putExtra(MainActivity.EXTRA_OPEN_URL, "$baseUrl/ativos/$ativoId")
        }
        startActivity(intent)
    }

    private fun shareDetail() {
        val detail = currentDetail ?: return
        val text = "Ativo ${detail.nome} (ID: ${detail.id}) - Patrimonio: ${detail.numeroPatrimonio} - Status: ${detail.status}"
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, text)
        }
        startActivity(Intent.createChooser(intent, "Compartilhar ativo"))
    }

    private fun copyId() {
        val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        clipboard.setPrimaryClip(ClipData.newPlainText("ativo_id", ativoId.toString()))
        Toast.makeText(this, "ID copiado: $ativoId", Toast.LENGTH_SHORT).show()
    }

    private fun showLoadingState() {
        progress.visibility = View.VISIBLE
        tvState.visibility = View.VISIBLE
        tvState.text = getString(R.string.state_loading)
        btnRetry.visibility = View.GONE
        scroll.visibility = View.GONE
        actions.visibility = View.GONE
    }

    private fun showContentState() {
        progress.visibility = View.GONE
        tvState.visibility = View.GONE
        btnRetry.visibility = View.GONE
        scroll.visibility = View.VISIBLE
        actions.visibility = View.VISIBLE
    }

    private fun showErrorState(message: String) {
        progress.visibility = View.GONE
        tvState.visibility = View.VISIBLE
        tvState.text = message
        btnRetry.visibility = View.VISIBLE
        scroll.visibility = View.GONE
        actions.visibility = View.GONE
    }

    private fun formatTimestamp(raw: String?): String {
        if (raw.isNullOrBlank()) return "-"
        return try {
            val normalized = raw.replace(' ', 'T').take(19)
            val parser = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.getDefault())
            val formatter = SimpleDateFormat("dd/MM/yyyy HH:mm", Locale.getDefault())
            val dt = parser.parse(normalized) ?: return raw.replace("T", " ").take(16)
            formatter.format(dt)
        } catch (_: Exception) {
            raw.replace("T", " ").take(16)
        }
    }

    companion object {
        const val EXTRA_BASE_URL = "extra_base_url"
        const val EXTRA_ATIVO_ID = "extra_ativo_id"
    }
}
