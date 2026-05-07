package com.planet.patrimonio.mobile

import android.annotation.SuppressLint
import android.os.Build
import android.content.Intent
import androidx.appcompat.app.AlertDialog
import android.provider.MediaStore
import android.net.Uri
import android.os.Bundle
import android.os.Parcelable
import android.view.MotionEvent
import android.view.Menu
import android.view.MenuItem
import android.view.View
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.Toast
import android.webkit.CookieManager
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.ProgressBar
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.widget.Toolbar
import androidx.core.content.FileProvider
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout
import com.planet.patrimonio.mobile.data.AlertsRepository
import com.planet.patrimonio.mobile.data.AlertsResult
import com.planet.patrimonio.mobile.data.network.ApiHttpClient
import com.planet.patrimonio.mobile.data.network.AuthSessionStore
import com.planet.patrimonio.mobile.ui.AtivosListActivity
import com.planet.patrimonio.mobile.ui.AlertsUiState
import com.planet.patrimonio.mobile.ui.AlertsViewModel
import com.planet.patrimonio.mobile.ui.AlertsViewModelFactory
import com.planet.patrimonio.mobile.ui.InventarioOfflineActivity
import com.planet.patrimonio.mobile.ui.OrdensListActivity
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private lateinit var webContainer: FrameLayout
    private lateinit var swipeRefresh: SwipeRefreshLayout
    private lateinit var progressBar: ProgressBar
    private lateinit var appUrl: String
    private lateinit var baseUrl: String
    private val appPrefs by lazy { getSharedPreferences(APP_PREFS, MODE_PRIVATE) }
    private val authSessionStore by lazy { AuthSessionStore(applicationContext) }
    private val apiHttpClient by lazy { ApiHttpClient(authSessionStore) }
    private val alertsViewModel: AlertsViewModel by viewModels {
        AlertsViewModelFactory(AlertsRepository(applicationContext))
    }

    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var cameraImageUri: Uri? = null
    private var loadErrorDialogVisible: Boolean = false

    private val fileChooserLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val callback = filePathCallback
        if (callback == null) {
            cameraImageUri = null
            return@registerForActivityResult
        }

        val resultUris = if (result.resultCode == RESULT_OK) {
            when {
                result.data?.data != null -> arrayOf(result.data?.data!!)
                cameraImageUri != null -> arrayOf(cameraImageUri!!)
                else -> emptyArray()
            }
        } else {
            emptyArray()
        }

        callback.onReceiveValue(resultUris)
        filePathCallback = null
        cameraImageUri = null
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        try {
            super.onCreate(savedInstanceState)
            setContentView(R.layout.activity_main)
            appUrl = resolveAppUrl()
            baseUrl = resolveBaseUrl(appUrl)

            setupToolbar()
            if (!setupViews()) return
            setupWebView()
            observeAlertsState()
            val initialUrl = intent.getStringExtra(EXTRA_OPEN_URL)

            if (savedInstanceState == null) {
                webView.loadUrl(initialUrl ?: appUrl)
            } else {
                webView.restoreState(savedInstanceState)
            }
        } catch (t: Throwable) {
            showStartupRecoveryDialog(t)
        }
    }

    private fun showStartupRecoveryDialog(error: Throwable) {
        val fallbackUrl = runCatching { resolveAppUrl() }.getOrElse { DEFAULT_URL }
        val details = error.javaClass.simpleName
        AlertDialog.Builder(this)
            .setTitle("Falha ao iniciar")
            .setMessage(
                "O app encontrou um erro na inicializacao ($details).\n\n" +
                    "Voce pode abrir o sistema no navegador enquanto corrigimos isso."
            )
            .setCancelable(false)
            .setPositiveButton("Abrir no navegador") { _, _ ->
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(fallbackUrl))) }
                finish()
            }
            .setNeutralButton("Configurar URL") { _, _ ->
                appUrl = fallbackUrl
                baseUrl = resolveBaseUrl(fallbackUrl)
                showUrlConfigDialog()
            }
            .setNegativeButton("Fechar") { _, _ -> finish() }
            .show()
    }

    private fun resolveAppUrl(): String {
        val overrideUrl = appPrefs.getString(KEY_APP_URL_OVERRIDE, null)
        val candidates = mutableListOf<String>()
        val sanitizedOverride = sanitizeUrl(overrideUrl)
        if (sanitizedOverride != null) {
            candidates.add(sanitizedOverride)
        } else if (!overrideUrl.isNullOrBlank()) {
            // Remove override stale/invalido (ex.: localhost em aparelho fisico).
            appPrefs.edit().remove(KEY_APP_URL_OVERRIDE).apply()
        }
        if (isProbablyEmulator()) {
            candidates.add(BuildConfig.APP_URL_EMULATOR)
            candidates.add(BuildConfig.APP_URL_DEVICE)
        } else {
            candidates.add(BuildConfig.APP_URL_DEVICE)
            candidates.add(BuildConfig.APP_URL_EMULATOR)
        }
        candidates.add(DEFAULT_URL)
        return candidates.mapNotNull { sanitizeUrl(it) }.distinct().firstOrNull() ?: DEFAULT_URL
    }

    private fun sanitizeUrl(raw: String?): String? {
        val trimmed = raw?.trim().orEmpty()
        if (trimmed.isBlank()) return null
        if (trimmed.contains("SEU_DOMINIO", ignoreCase = true)) return null
        val normalized = if (trimmed.startsWith("http://", true) || trimmed.startsWith("https://", true)) {
            trimmed
        } else if (BuildConfig.DEBUG) {
            "http://$trimmed"
        } else {
            "https://$trimmed"
        }
        val parsed = Uri.parse(normalized)
        val host = parsed.host?.lowercase() ?: return null

        if (isLoopbackHost(host)) return null

        val sourceScheme = (parsed.scheme ?: "http").lowercase()
        if (!BuildConfig.DEBUG && sourceScheme != "https") return null
        val forceHttp = BuildConfig.DEBUG && sourceScheme == "https" && (isLoopbackHost(host) || isPrivateIpv4Host(host))
        val scheme = if (forceHttp) "http" else sourceScheme
        val portPart = if (parsed.port != -1) ":${parsed.port}" else ""
        val pathPart = parsed.encodedPath?.takeIf { it.isNotBlank() && it != "/" }.orEmpty()
        val queryPart = parsed.encodedQuery?.let { "?$it" }.orEmpty()

        return "$scheme://$host$portPart$pathPart$queryPart"
    }

    private fun isLoopbackHost(host: String): Boolean {
        return host == "localhost" || host == "127.0.0.1" || host == "::1"
    }

    private fun isPrivateIpv4Host(host: String): Boolean {
        val parts = host.split(".")
        if (parts.size != 4) return false
        val nums = parts.mapNotNull { it.toIntOrNull() }
        if (nums.size != 4) return false
        if (nums.any { it !in 0..255 }) return false

        return nums[0] == 10 ||
            (nums[0] == 172 && nums[1] in 16..31) ||
            (nums[0] == 192 && nums[1] == 168)
    }

    private fun showConnectionErrorDialog(failingUrl: String?, description: String?) {
        if (isFinishing || loadErrorDialogVisible) return
        loadErrorDialogVisible = true

        val message = buildString {
            appendLine("Nao foi possivel carregar a pagina.")
            appendLine()
            if (!failingUrl.isNullOrBlank()) appendLine("URL: $failingUrl")
            if (!description.isNullOrBlank()) appendLine("Erro: $description")
            val failingHost = runCatching { Uri.parse(failingUrl).host?.lowercase() }.getOrNull()
            if (failingHost != null && isLoopbackHost(failingHost)) {
                appendLine()
                appendLine("Dica: nao use 127.0.0.1/localhost no app.")
                appendLine("Use o IP da rede local, ex.: $DEFAULT_URL")
            }
        }

        AlertDialog.Builder(this)
            .setTitle("Pagina web nao disponivel")
            .setMessage(message)
            .setCancelable(false)
            .setPositiveButton("Tentar novamente") { _, _ ->
                loadErrorDialogVisible = false
                webView.loadUrl(appUrl)
            }
            .setNeutralButton("Configurar URL") { _, _ ->
                loadErrorDialogVisible = false
                showUrlConfigDialog()
            }
            .setNegativeButton("Fechar") { _, _ ->
                loadErrorDialogVisible = false
            }
            .show()
    }

    private fun showUrlConfigDialog() {
        val input = EditText(this).apply {
            setText(appUrl)
            hint = "http://192.168.0.100:5000/login"
            setSingleLine(true)
        }
        AlertDialog.Builder(this)
            .setTitle("Configurar endereco do sistema")
            .setMessage("Informe a URL completa para abrir no app.")
            .setView(input)
            .setPositiveButton("Salvar e abrir") { _, _ ->
                val newUrl = sanitizeUrl(input.text?.toString())
                if (newUrl == null) {
                    Toast.makeText(this, "URL invalida.", Toast.LENGTH_LONG).show()
                    return@setPositiveButton
                }
                appPrefs.edit().putString(KEY_APP_URL_OVERRIDE, newUrl).apply()
                appUrl = newUrl
                baseUrl = resolveBaseUrl(newUrl)
                webView.loadUrl(appUrl)
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun resolveBaseUrl(url: String): String {
        val uri = Uri.parse(url)
        val scheme = uri.scheme ?: "http"
        val host = uri.host ?: return url
        val portPart = if (uri.port != -1) ":${uri.port}" else ""
        return "$scheme://$host$portPart"
    }

    private fun isProbablyEmulator(): Boolean {
        return Build.FINGERPRINT.contains("generic", true) ||
            Build.MODEL.contains("Emulator", true) ||
            Build.MODEL.contains("Android SDK built for", true) ||
            Build.MANUFACTURER.contains("Genymotion", true) ||
            Build.BRAND.startsWith("generic") && Build.DEVICE.startsWith("generic") ||
            Build.PRODUCT == "google_sdk"
    }

    private fun setupToolbar() {
        val toolbar = findViewById<Toolbar>(R.id.toolbar)
        setSupportActionBar(toolbar)
    }

    private fun setupViews(): Boolean {
        webContainer = findViewById(R.id.webContainer)
        swipeRefresh = findViewById(R.id.swipeRefresh)
        progressBar = findViewById(R.id.progressBar)

        val createdWebView = try {
            WebView(this)
        } catch (_: Throwable) {
            null
        }
        if (createdWebView == null) {
            showWebViewUnavailableDialog()
            return false
        }
        webView = createdWebView
        webView.layoutParams = FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT,
            FrameLayout.LayoutParams.MATCH_PARENT
        )
        webContainer.addView(webView)
        swipeRefresh.setOnChildScrollUpCallback { _, _ ->
            webView.canScrollVertically(-1)
        }

        var touchStartY = 0f
        webView.setOnTouchListener { _, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    touchStartY = event.y
                    swipeRefresh.isEnabled = webView.scrollY == 0
                }
                MotionEvent.ACTION_MOVE -> {
                    val movingDown = event.y > touchStartY
                    swipeRefresh.isEnabled = webView.scrollY == 0 && movingDown
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    swipeRefresh.isEnabled = webView.scrollY == 0
                }
            }
            false
        }

        swipeRefresh.setOnRefreshListener {
            webView.reload()
        }
        return true
    }

    private fun showWebViewUnavailableDialog() {
        AlertDialog.Builder(this)
            .setTitle("WebView indisponivel")
            .setMessage("Este aparelho esta sem Android System WebView ativo. Atualize/ative o WebView e tente novamente.")
            .setCancelable(false)
            .setPositiveButton("Abrir no navegador") { _, _ ->
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(appUrl)))
                finish()
            }
            .setNegativeButton("Fechar") { _, _ -> finish() }
            .show()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView() {
        // Configurar cookies com suporte a third-party
        CookieManager.getInstance().apply {
            setAcceptCookie(true)
            setAcceptThirdPartyCookies(webView, true)
            flush()
        }

        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            
            // OTIMIZAÇÃO: Cache Strategy - usa cache quando disponível
            cacheMode = WebSettings.LOAD_DEFAULT
            
            // Configurações adicionais de performance
            loadWithOverviewMode = true
            useWideViewPort = true
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            
            // Permitir acesso a arquivos locais
            allowFileAccess = true
            
            // Desabilitar zoom (melhor experiência mobile)
            builtInZoomControls = false
            displayZoomControls = false
            setSupportZoom(false)
            
            // Otimizar carregamento
            blockNetworkImage = false
            setNeedInitialFocus(false)
        }
        webView.setLayerType(View.LAYER_TYPE_HARDWARE, null)
        
        // Configurar cores do pull-to-refresh
        swipeRefresh.setColorSchemeColors(
            resources.getColor(R.color.brand_primary, theme),
            resources.getColor(R.color.brand_accent, theme)
        )

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val uri = request?.url ?: return false
                val targetHost = Uri.parse(appUrl).host

                return if ((uri.scheme == "http" || uri.scheme == "https") && uri.host == targetHost) {
                    false
                } else {
                    startActivity(Intent(Intent.ACTION_VIEW, uri))
                    true
                }
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                swipeRefresh.isRefreshing = false
                progressBar.visibility = View.GONE
                loadErrorDialogVisible = false
                super.onPageFinished(view, url)
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                if (request?.isForMainFrame == true) {
                    swipeRefresh.isRefreshing = false
                    progressBar.visibility = View.GONE
                    showConnectionErrorDialog(request.url?.toString(), error?.description?.toString())
                }
                super.onReceivedError(view, request, error)
            }

            override fun onReceivedHttpError(
                view: WebView?,
                request: WebResourceRequest?,
                errorResponse: WebResourceResponse?
            ) {
                if (request?.isForMainFrame == true && (errorResponse?.statusCode ?: 200) >= 400) {
                    swipeRefresh.isRefreshing = false
                    progressBar.visibility = View.GONE
                    showConnectionErrorDialog(
                        request.url?.toString(),
                        "HTTP ${errorResponse?.statusCode ?: 0}"
                    )
                }
                super.onReceivedHttpError(view, request, errorResponse)
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onProgressChanged(view: WebView?, newProgress: Int) {
                progressBar.progress = newProgress
                progressBar.visibility = if (newProgress < 100) View.VISIBLE else View.GONE
                super.onProgressChanged(view, newProgress)
            }

            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                this@MainActivity.filePathCallback?.onReceiveValue(null)
                this@MainActivity.filePathCallback = filePathCallback

                val galleryIntent = Intent(Intent.ACTION_GET_CONTENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "image/*"
                }

                val extraIntents = mutableListOf<Intent>()
                val captureIntent = Intent(MediaStore.ACTION_IMAGE_CAPTURE)
                if (captureIntent.resolveActivity(packageManager) != null) {
                    val imageFile = File.createTempFile("capture_", ".jpg", cacheDir)
                    val authority = "${BuildConfig.APPLICATION_ID}.fileprovider"
                    cameraImageUri = FileProvider.getUriForFile(this@MainActivity, authority, imageFile)
                    captureIntent.putExtra(MediaStore.EXTRA_OUTPUT, cameraImageUri)
                    captureIntent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    captureIntent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
                    extraIntents.add(captureIntent)
                }

                val chooserIntent = Intent(Intent.ACTION_CHOOSER).apply {
                    putExtra(Intent.EXTRA_INTENT, galleryIntent)
                    putExtra(Intent.EXTRA_TITLE, "Selecionar imagem")
                    if (extraIntents.isNotEmpty()) {
                        putExtra(Intent.EXTRA_INITIAL_INTENTS, extraIntents.toTypedArray<Parcelable>())
                    }
                }

                fileChooserLauncher.launch(chooserIntent)
                return true
            }
        }
    }

    override fun onCreateOptionsMenu(menu: Menu?): Boolean {
        menuInflater.inflate(R.menu.main_menu, menu)
        return true
    }

    override fun onOptionsItemSelected(item: MenuItem): Boolean {
        return when (item.itemId) {
            R.id.action_home -> {
                webView.loadUrl(appUrl)
                true
            }
            R.id.action_ativos -> {
                openAtivosNative()
                true
            }
            R.id.action_ordens_servico -> {
                openOrdensNative()
                true
            }
            R.id.action_inventario_offline -> {
                openInventarioOffline()
                true
            }
            R.id.action_setores -> {
                webView.loadUrl("$baseUrl/setores")
                true
            }
            R.id.action_usuarios -> {
                webView.loadUrl("$baseUrl/usuarios")
                true
            }
            R.id.action_logout -> {
                performLogout()
                true
            }

            R.id.action_refresh -> {
                webView.reload()
                true
            }

            R.id.action_alertas -> {
                fetchAlertsAndShowDialog()
                true
            }

            R.id.action_open_browser -> {
                val current = webView.url ?: appUrl
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(current)))
                true
            }

            else -> super.onOptionsItemSelected(item)
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        webView.saveState(outState)
        super.onSaveInstanceState(outState)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack()
        } else {
            super.onBackPressed()
        }
    }

    private fun fetchAlertsAndShowDialog() {
        val cookieValue = CookieManager.getInstance().getCookie(baseUrl)
        alertsViewModel.fetch(baseUrl, cookieValue)
    }

    private fun observeAlertsState() {
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                alertsViewModel.uiState.collect { state ->
                    when (state) {
                        is AlertsUiState.Idle -> Unit
                        is AlertsUiState.Loading -> {
                            progressBar.visibility = View.VISIBLE
                        }
                        is AlertsUiState.Success -> {
                            progressBar.visibility = View.GONE
                            when (val result = state.result) {
                                is AlertsResult.Unauthorized -> {
                                    handleSessionExpired()
                                }
                                is AlertsResult.Error -> {
                                    Toast.makeText(
                                        this@MainActivity,
                                        "Falha ao consultar alertas.",
                                        Toast.LENGTH_LONG
                                    ).show()
                                }
                                is AlertsResult.Success -> {
                                    showAlertsDialog(result.summary.osUrgentes, result.summary.osAtrasadas, result.summary.transferenciasPendentes, result.summary.limiteHoras, false)
                                }
                                is AlertsResult.Cached -> {
                                    showAlertsDialog(result.summary.osUrgentes, result.summary.osAtrasadas, result.summary.transferenciasPendentes, result.summary.limiteHoras, true)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private fun showAlertsDialog(
        osUrgentes: Int,
        osAtrasadas: Int,
        transferenciasPendentes: Int,
        limiteHoras: Int,
        fromCache: Boolean
    ) {
        val message = buildString {
            appendLine("Resumo operacional")
            appendLine("")
            appendLine("• OS urgentes: $osUrgentes")
            appendLine("• OS atrasadas: $osAtrasadas")
            appendLine("• Transferências sem confirmação (>${limiteHoras}h): $transferenciasPendentes")
            if (fromCache) {
                appendLine("")
                appendLine("(Mostrando último cache local)")
            }
        }
        AlertDialog.Builder(this)
            .setTitle("Alertas")
            .setMessage(message)
            .setPositiveButton("Abrir Dashboard") { _, _ -> webView.loadUrl("$baseUrl/dashboard") }
            .setNegativeButton("Fechar", null)
            .show()
    }

    private fun handleSessionExpired() {
        Toast.makeText(
            this,
            "Sessao expirada. Faca login novamente.",
            Toast.LENGTH_LONG
        ).show()
        webView.loadUrl("$baseUrl/login")
    }

    private fun openAtivosNative() {
        val intent = Intent(this, AtivosListActivity::class.java).apply {
            putExtra(AtivosListActivity.EXTRA_BASE_URL, baseUrl)
        }
        startActivity(intent)
    }

    private fun openOrdensNative() {
        val intent = Intent(this, OrdensListActivity::class.java).apply {
            putExtra(OrdensListActivity.EXTRA_BASE_URL, baseUrl)
        }
        startActivity(intent)
    }

    private fun openInventarioOffline() {
        val intent = Intent(this, InventarioOfflineActivity::class.java).apply {
            putExtra(InventarioOfflineActivity.EXTRA_BASE_URL, baseUrl)
        }
        startActivity(intent)
    }

    private fun performLogout() {
        val cookieValue = CookieManager.getInstance().getCookie(baseUrl)
        lifecycleScope.launch {
            withContext(Dispatchers.IO) {
                apiHttpClient.logout(baseUrl, cookieValue)
            }
            CookieManager.getInstance().removeAllCookies(null)
            CookieManager.getInstance().flush()
            webView.loadUrl("$baseUrl/logout")
        }
    }

    companion object {
        const val EXTRA_OPEN_URL = "extra_open_url"
        private const val APP_PREFS = "app_config"
        private const val KEY_APP_URL_OVERRIDE = "app_url_override"
        private val DEFAULT_URL: String
            get() = if (BuildConfig.DEBUG) "http://192.168.11.9:5000" else BuildConfig.APP_URL_DEVICE
    }
}
