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
import com.planet.patrimonio.mobile.data.OrdemDetail
import com.planet.patrimonio.mobile.data.OrdemDetailResult
import com.planet.patrimonio.mobile.data.OrdensRepository
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class OrdemDetailActivity : AppCompatActivity() {
    private lateinit var repository: OrdensRepository
    private lateinit var baseUrl: String
    private var osId: Int = 0
    private var currentDetail: OrdemDetail? = null

    private lateinit var progress: ProgressBar
    private lateinit var tvTitle: TextView
    private lateinit var tvResumo: TextView
    private lateinit var tvChecklist: TextView
    private lateinit var tvAnexos: TextView
    private lateinit var tvLaudo: TextView
    private lateinit var tvState: TextView
    private lateinit var btnRetry: Button
    private lateinit var scroll: ScrollView
    private lateinit var actions: LinearLayout

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_ordem_detail)

        repository = OrdensRepository(applicationContext)
        baseUrl = intent.getStringExtra(EXTRA_BASE_URL).orEmpty()
        osId = intent.getIntExtra(EXTRA_OS_ID, 0)

        if (baseUrl.isBlank() || osId <= 0) {
            Toast.makeText(this, "Parametros invalidos para detalhe da OS.", Toast.LENGTH_LONG).show()
            finish()
            return
        }

        progress = findViewById(R.id.progressOsDetail)
        tvTitle = findViewById(R.id.tvOsDetailTitle)
        tvResumo = findViewById(R.id.tvOsResumo)
        tvChecklist = findViewById(R.id.tvOsChecklist)
        tvAnexos = findViewById(R.id.tvOsAnexos)
        tvLaudo = findViewById(R.id.tvOsLaudo)
        tvState = findViewById(R.id.tvStateOsDetail)
        btnRetry = findViewById(R.id.btnRetryOsDetail)
        scroll = findViewById(R.id.scrollOsDetail)
        actions = findViewById(R.id.layoutOsActions)

        findViewById<Button>(R.id.btnOsOpenWeb).setOnClickListener { openWebView() }
        findViewById<Button>(R.id.btnOsShare).setOnClickListener { shareDetail() }
        findViewById<Button>(R.id.btnOsCopyId).setOnClickListener { copyId() }
        btnRetry.setOnClickListener { loadDetail() }

        loadDetail()
    }

    private fun loadDetail() {
        val cookieValue = CookieManager.getInstance().getCookie(baseUrl)
        showLoadingState()
        lifecycleScope.launch {
            val result = withContext(Dispatchers.IO) {
                repository.fetchDetail(baseUrl, cookieValue, osId)
            }

            when (result) {
                is OrdemDetailResult.Success -> {
                    render(result.detail)
                    showContentState()
                }
                OrdemDetailResult.Unauthorized -> {
                    Toast.makeText(this@OrdemDetailActivity, "Sessao expirada.", Toast.LENGTH_LONG).show()
                    finish()
                }
                OrdemDetailResult.NotFound -> {
                    Toast.makeText(this@OrdemDetailActivity, "OS nao encontrada.", Toast.LENGTH_LONG).show()
                    finish()
                }
                OrdemDetailResult.Error -> {
                    showErrorState(getString(R.string.state_error_generic))
                }
            }
        }
    }

    private fun render(detail: OrdemDetail) {
        currentDetail = detail
        tvTitle.text = "${detail.numeroOs} (#${detail.id})"
        tvResumo.text = buildString {
            appendLine("Ativo: ${detail.ativoNome ?: "-"} (${detail.ativoPatrimonio ?: "-"})")
            appendLine("Status/Prioridade: ${detail.status} / ${detail.prioridade}")
            appendLine("Atrasada: ${if (detail.atrasada) "Sim" else "Nao"}")
            appendLine("Tecnico: ${detail.tecnico ?: "-"}")
            appendLine("Aberta por: ${detail.usuarioAbertura ?: "-"}")
            append("Problema: ${detail.descricaoProblema}")
        }

        tvChecklist.text = if (detail.checklist.isEmpty()) {
            "Sem checklist."
        } else {
            detail.checklist.joinToString("\n\n") { c ->
                val status = if (c.concluido) "Concluido" else "Pendente"
                "• ${c.item} ($status)\nResp: ${c.usuario ?: "-"}\nObs: ${c.observacao ?: "-"}"
            }
        }

        tvAnexos.text = if (detail.anexos.isEmpty()) {
            "Sem anexos."
        } else {
            detail.anexos.joinToString("\n") { a ->
                "• ${a.nomeOriginal} (${a.usuario ?: "-"})"
            }
        }

        tvLaudo.text = detail.laudo ?: "Sem laudo." 
    }

    private fun openWebView() {
        val intent = Intent(this, MainActivity::class.java).apply {
            putExtra(MainActivity.EXTRA_OPEN_URL, "$baseUrl/ordens-servico/$osId")
        }
        startActivity(intent)
    }

    private fun shareDetail() {
        val detail = currentDetail ?: return
        val text = "OS ${detail.numeroOs} (ID: ${detail.id}) - Status: ${detail.status} - Prioridade: ${detail.prioridade}"
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, text)
        }
        startActivity(Intent.createChooser(intent, "Compartilhar OS"))
    }

    private fun copyId() {
        val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        clipboard.setPrimaryClip(ClipData.newPlainText("os_id", osId.toString()))
        Toast.makeText(this, "ID copiado: $osId", Toast.LENGTH_SHORT).show()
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

    companion object {
        const val EXTRA_BASE_URL = "extra_base_url"
        const val EXTRA_OS_ID = "extra_os_id"
    }
}
