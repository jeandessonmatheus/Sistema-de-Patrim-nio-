package com.planet.patrimonio.mobile.ui

import android.os.Bundle
import android.webkit.CookieManager
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.planet.patrimonio.mobile.R
import com.planet.patrimonio.mobile.data.network.ApiHttpClient
import com.planet.patrimonio.mobile.data.network.AuthSessionStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

class InventarioOfflineActivity : AppCompatActivity() {
    private lateinit var baseUrl: String
    private lateinit var etPatrimonio: EditText
    private lateinit var etObservacao: EditText
    private lateinit var tvState: TextView
    private lateinit var tvItems: TextView
    private val prefs by lazy { getSharedPreferences(PREFS, MODE_PRIVATE) }
    private val api by lazy { ApiHttpClient(AuthSessionStore(applicationContext)) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_inventario_offline)
        baseUrl = intent.getStringExtra(EXTRA_BASE_URL).orEmpty()
        if (baseUrl.isBlank()) {
            Toast.makeText(this, "URL base invalida.", Toast.LENGTH_LONG).show()
            finish()
            return
        }

        etPatrimonio = findViewById(R.id.etPatrimonioOffline)
        etObservacao = findViewById(R.id.etObservacaoOffline)
        tvState = findViewById(R.id.tvOfflineState)
        tvItems = findViewById(R.id.tvOfflineItems)

        findViewById<Button>(R.id.btnSalvarOffline).setOnClickListener { saveOffline() }
        findViewById<Button>(R.id.btnSincronizarOffline).setOnClickListener { syncOffline() }
        renderItems()
    }

    private fun pendingItems(): JSONArray {
        return JSONArray(prefs.getString(KEY_ITEMS, "[]") ?: "[]")
    }

    private fun saveItems(items: JSONArray) {
        prefs.edit().putString(KEY_ITEMS, items.toString()).apply()
    }

    private fun saveOffline() {
        val numero = etPatrimonio.text.toString().trim()
        if (numero.isBlank()) {
            Toast.makeText(this, "Informe o patrimonio.", Toast.LENGTH_LONG).show()
            return
        }
        val items = pendingItems()
        items.put(
            JSONObject()
                .put("numero_patrimonio", numero)
                .put("status_conferencia", "encontrado")
                .put("observacao", etObservacao.text.toString().trim())
        )
        saveItems(items)
        etPatrimonio.text?.clear()
        etObservacao.text?.clear()
        renderItems()
    }

    private fun syncOffline() {
        val items = pendingItems()
        if (items.length() == 0) {
            Toast.makeText(this, "Nada pendente para sincronizar.", Toast.LENGTH_LONG).show()
            return
        }
        tvState.text = "Sincronizando..."
        val cookieValue = CookieManager.getInstance().getCookie(baseUrl)
        lifecycleScope.launch {
            val response = withContext(Dispatchers.IO) {
                api.postJson(
                    baseUrl = baseUrl,
                    path = "/api/v1/inventario-sync",
                    body = JSONObject().put("items", items).toString(),
                    cookieValue = cookieValue
                )
            }
            if (response.statusCode in 200..299) {
                saveItems(JSONArray())
                tvState.text = "Sincronizado com sucesso."
            } else {
                tvState.text = "Falha ao sincronizar. Os dados continuam salvos offline."
            }
            renderItems()
        }
    }

    private fun renderItems() {
        val items = pendingItems()
        tvState.text = "Pendentes offline: ${items.length()}"
        val lines = mutableListOf<String>()
        for (i in 0 until items.length()) {
            val item = items.getJSONObject(i)
            lines.add("${i + 1}. ${item.optString("numero_patrimonio")} - ${item.optString("observacao", "-")}")
        }
        tvItems.text = lines.joinToString(separator = "\n")
    }

    companion object {
        const val EXTRA_BASE_URL = "extra_base_url"
        private const val PREFS = "inventario_offline"
        private const val KEY_ITEMS = "items"
    }
}
