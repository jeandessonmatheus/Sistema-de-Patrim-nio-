package com.planet.patrimonio.mobile.data

import android.content.Context
import com.planet.patrimonio.mobile.data.network.ApiHttpClient
import com.planet.patrimonio.mobile.data.network.AuthSessionStore
import org.json.JSONObject
import java.net.URLEncoder
import java.nio.charset.StandardCharsets

data class AtivoListItem(
    val id: Int,
    val numeroPatrimonio: String,
    val nome: String,
    val status: String,
    val setor: String?
)

data class AtivoHistoricoItem(
    val acao: String,
    val usuario: String?,
    val timestamp: String?
)

data class AtivoTransferenciaItem(
    val status: String,
    val setorOrigem: String?,
    val setorDestino: String?,
    val createdAt: String?
)

data class AtivoDetail(
    val id: Int,
    val numeroPatrimonio: String,
    val nome: String,
    val marca: String?,
    val modelo: String?,
    val status: String,
    val observacoes: String?,
    val categoria: String?,
    val setor: String?,
    val historico: List<AtivoHistoricoItem>,
    val transferencias: List<AtivoTransferenciaItem>
)

sealed class AtivosResult {
    data class Success(
        val items: List<AtivoListItem>,
        val page: Int,
        val perPage: Int,
        val total: Int,
        val pages: Int
    ) : AtivosResult()

    object Unauthorized : AtivosResult()
    object Error : AtivosResult()
}

sealed class AtivoDetailResult {
    data class Success(val detail: AtivoDetail) : AtivoDetailResult()
    object Unauthorized : AtivoDetailResult()
    object NotFound : AtivoDetailResult()
    object Error : AtivoDetailResult()
}

class AtivosRepository(context: Context) {
    private val sessionStore = AuthSessionStore(context)
    private val httpClient = ApiHttpClient(sessionStore)

    fun fetch(
        baseUrl: String,
        cookieValue: String?,
        busca: String = "",
        page: Int = 1,
        perPage: Int = 20
    ): AtivosResult {
        return try {
            if (!cookieValue.isNullOrBlank() && !sessionStore.hasAnySession()) {
                httpClient.bootstrapApiSession(baseUrl, cookieValue)
            }

            val buscaEncoded = URLEncoder.encode(busca, StandardCharsets.UTF_8.toString())
            val path = "/api/v1/ativos?page=$page&per_page=$perPage&busca=$buscaEncoded"
            val response = httpClient.get(baseUrl, path, cookieValue)

            if (response.statusCode == 401) return AtivosResult.Unauthorized
            if (response.statusCode !in 200..299) return AtivosResult.Error

            val json = JSONObject(response.body)
            val arr = json.optJSONArray("items")
            val items = mutableListOf<AtivoListItem>()
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    val item = arr.optJSONObject(i) ?: continue
                    items.add(
                        AtivoListItem(
                            id = item.optInt("id", 0),
                            numeroPatrimonio = item.optString("numero_patrimonio", ""),
                            nome = item.optString("nome", ""),
                            status = item.optString("status", ""),
                            setor = item.optString("setor", "").ifBlank { null }
                        )
                    )
                }
            }

            val pg = json.optJSONObject("pagination") ?: JSONObject()
            AtivosResult.Success(
                items = items,
                page = pg.optInt("page", page),
                perPage = pg.optInt("per_page", perPage),
                total = pg.optInt("total", items.size),
                pages = pg.optInt("pages", 1)
            )
        } catch (_: Exception) {
            AtivosResult.Error
        }
    }

    fun fetchDetail(baseUrl: String, cookieValue: String?, ativoId: Int): AtivoDetailResult {
        return try {
            if (!cookieValue.isNullOrBlank() && !sessionStore.hasAnySession()) {
                httpClient.bootstrapApiSession(baseUrl, cookieValue)
            }
            val response = httpClient.get(baseUrl, "/api/v1/ativos/$ativoId", cookieValue)
            if (response.statusCode == 401) return AtivoDetailResult.Unauthorized
            if (response.statusCode == 404) return AtivoDetailResult.NotFound
            if (response.statusCode !in 200..299) return AtivoDetailResult.Error

            val json = JSONObject(response.body)
            val historicoJson = json.optJSONArray("historico")
            val historico = mutableListOf<AtivoHistoricoItem>()
            if (historicoJson != null) {
                for (i in 0 until historicoJson.length()) {
                    val row = historicoJson.optJSONObject(i) ?: continue
                    historico.add(
                        AtivoHistoricoItem(
                            acao = row.optString("acao", ""),
                            usuario = row.optString("usuario", "").ifBlank { null },
                            timestamp = row.optString("timestamp", "").ifBlank { null }
                        )
                    )
                }
            }

            val transferenciasJson = json.optJSONArray("transferencias")
            val transferencias = mutableListOf<AtivoTransferenciaItem>()
            if (transferenciasJson != null) {
                for (i in 0 until transferenciasJson.length()) {
                    val row = transferenciasJson.optJSONObject(i) ?: continue
                    transferencias.add(
                        AtivoTransferenciaItem(
                            status = row.optString("status", ""),
                            setorOrigem = row.optString("setor_origem", "").ifBlank { null },
                            setorDestino = row.optString("setor_destino", "").ifBlank { null },
                            createdAt = row.optString("created_at", "").ifBlank { null }
                        )
                    )
                }
            }

            AtivoDetailResult.Success(
                AtivoDetail(
                    id = json.optInt("id", 0),
                    numeroPatrimonio = json.optString("numero_patrimonio", ""),
                    nome = json.optString("nome", ""),
                    marca = json.optString("marca", "").ifBlank { null },
                    modelo = json.optString("modelo", "").ifBlank { null },
                    status = json.optString("status", ""),
                    observacoes = json.optString("observacoes", "").ifBlank { null },
                    categoria = json.optString("categoria", "").ifBlank { null },
                    setor = json.optString("setor", "").ifBlank { null },
                    historico = historico,
                    transferencias = transferencias
                )
            )
        } catch (_: Exception) {
            AtivoDetailResult.Error
        }
    }
}
