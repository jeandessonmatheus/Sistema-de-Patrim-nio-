package com.planet.patrimonio.mobile.data

import android.content.Context
import com.planet.patrimonio.mobile.data.network.ApiHttpClient
import com.planet.patrimonio.mobile.data.network.AuthSessionStore
import org.json.JSONObject

data class AlertsSummary(
    val osUrgentes: Int,
    val osAtrasadas: Int,
    val transferenciasPendentes: Int,
    val limiteHoras: Int
)

sealed class AlertsResult {
    data class Success(val summary: AlertsSummary) : AlertsResult()
    data class Cached(val summary: AlertsSummary) : AlertsResult()
    object Unauthorized : AlertsResult()
    object Error : AlertsResult()
}

class AlertsRepository(private val context: Context) {
    private val prefs = context.getSharedPreferences("alerts_cache", Context.MODE_PRIVATE)
    private val sessionStore = AuthSessionStore(context)
    private val httpClient = ApiHttpClient(sessionStore)

    private fun saveCache(summary: AlertsSummary) {
        val json = JSONObject().apply {
            put("os_urgentes", summary.osUrgentes)
            put("os_atrasadas", summary.osAtrasadas)
            put("transferencias_sem_confirmacao", summary.transferenciasPendentes)
            put("transferencia_horas_limite", summary.limiteHoras)
        }
        prefs.edit().putString("summary", json.toString()).apply()
    }

    private fun readCache(): AlertsSummary? {
        val raw = prefs.getString("summary", null) ?: return null
        return try {
            val json = JSONObject(raw)
            AlertsSummary(
                osUrgentes = json.optInt("os_urgentes", 0),
                osAtrasadas = json.optInt("os_atrasadas", 0),
                transferenciasPendentes = json.optInt("transferencias_sem_confirmacao", 0),
                limiteHoras = json.optInt("transferencia_horas_limite", 24)
            )
        } catch (_: Exception) {
            null
        }
    }

    fun fetch(baseUrl: String, cookieValue: String?): AlertsResult {
        return try {
            if (!cookieValue.isNullOrBlank() && !sessionStore.hasAnySession()) {
                httpClient.bootstrapApiSession(baseUrl, cookieValue)
            }

            val response = httpClient.get(
                baseUrl = baseUrl,
                path = "/api/v1/alertas",
                cookieValue = cookieValue
            )
            val statusCode = response.statusCode
            if (statusCode == 401) return AlertsResult.Unauthorized
            if (statusCode !in 200..299) return AlertsResult.Error

            val json = JSONObject(response.body)
            val resumo = json.optJSONObject("resumo") ?: JSONObject()
            AlertsResult.Success(
                AlertsSummary(
                    osUrgentes = resumo.optInt("os_urgentes", 0),
                    osAtrasadas = resumo.optInt("os_atrasadas", 0),
                    transferenciasPendentes = resumo.optInt("transferencias_sem_confirmacao", 0),
                    limiteHoras = resumo.optInt("transferencia_horas_limite", 24)
                )
            ).also {
                saveCache(it.summary)
            }
        } catch (_: Exception) {
            val cached = readCache()
            if (cached != null) AlertsResult.Cached(cached) else AlertsResult.Error
        }
    }
}
