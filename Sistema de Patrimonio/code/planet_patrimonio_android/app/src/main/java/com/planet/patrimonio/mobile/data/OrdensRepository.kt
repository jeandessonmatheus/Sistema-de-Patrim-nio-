package com.planet.patrimonio.mobile.data

import android.content.Context
import com.planet.patrimonio.mobile.data.network.ApiHttpClient
import com.planet.patrimonio.mobile.data.network.AuthSessionStore
import org.json.JSONObject
import java.net.URLEncoder
import java.nio.charset.StandardCharsets

data class OrdemServicoListItem(
    val id: Int,
    val numeroOs: String,
    val ativo: String?,
    val prioridade: String,
    val status: String,
    val atrasada: Boolean
)

data class OrdemChecklistItem(
    val item: String,
    val concluido: Boolean,
    val observacao: String?,
    val usuario: String?
)

data class OrdemAnexoItem(
    val nomeOriginal: String,
    val arquivoPath: String,
    val usuario: String?
)

data class OrdemDetail(
    val id: Int,
    val numeroOs: String,
    val ativoNome: String?,
    val ativoPatrimonio: String?,
    val descricaoProblema: String,
    val prioridade: String,
    val status: String,
    val atrasada: Boolean,
    val tecnico: String?,
    val usuarioAbertura: String?,
    val checklist: List<OrdemChecklistItem>,
    val anexos: List<OrdemAnexoItem>,
    val laudo: String?
)

sealed class OrdensResult {
    data class Success(
        val items: List<OrdemServicoListItem>,
        val page: Int,
        val perPage: Int,
        val total: Int,
        val pages: Int
    ) : OrdensResult()

    object Unauthorized : OrdensResult()
    object Error : OrdensResult()
}

sealed class OrdemDetailResult {
    data class Success(val detail: OrdemDetail) : OrdemDetailResult()
    object Unauthorized : OrdemDetailResult()
    object NotFound : OrdemDetailResult()
    object Error : OrdemDetailResult()
}

class OrdensRepository(context: Context) {
    private val sessionStore = AuthSessionStore(context)
    private val httpClient = ApiHttpClient(sessionStore)

    fun fetch(
        baseUrl: String,
        cookieValue: String?,
        status: String = "",
        prioridade: String = "",
        page: Int = 1,
        perPage: Int = 20
    ): OrdensResult {
        return try {
            if (!cookieValue.isNullOrBlank() && !sessionStore.hasAnySession()) {
                httpClient.bootstrapApiSession(baseUrl, cookieValue)
            }

            val statusEncoded = URLEncoder.encode(status, StandardCharsets.UTF_8.toString())
            val prioridadeEncoded = URLEncoder.encode(prioridade, StandardCharsets.UTF_8.toString())
            val path = "/api/v1/ordens-servico?page=$page&per_page=$perPage&status=$statusEncoded&prioridade=$prioridadeEncoded"
            val response = httpClient.get(baseUrl, path, cookieValue)

            if (response.statusCode == 401) return OrdensResult.Unauthorized
            if (response.statusCode !in 200..299) return OrdensResult.Error

            val json = JSONObject(response.body)
            val arr = json.optJSONArray("items")
            val items = mutableListOf<OrdemServicoListItem>()
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    val item = arr.optJSONObject(i) ?: continue
                    items.add(
                        OrdemServicoListItem(
                            id = item.optInt("id", 0),
                            numeroOs = item.optString("numero_os", ""),
                            ativo = item.optString("ativo", "").ifBlank { null },
                            prioridade = item.optString("prioridade", ""),
                            status = item.optString("status", ""),
                            atrasada = item.optBoolean("atrasada", false)
                        )
                    )
                }
            }

            val pg = json.optJSONObject("pagination") ?: JSONObject()
            OrdensResult.Success(
                items = items,
                page = pg.optInt("page", page),
                perPage = pg.optInt("per_page", perPage),
                total = pg.optInt("total", items.size),
                pages = pg.optInt("pages", 1)
            )
        } catch (_: Exception) {
            OrdensResult.Error
        }
    }

    fun fetchDetail(baseUrl: String, cookieValue: String?, osId: Int): OrdemDetailResult {
        return try {
            if (!cookieValue.isNullOrBlank() && !sessionStore.hasAnySession()) {
                httpClient.bootstrapApiSession(baseUrl, cookieValue)
            }
            val response = httpClient.get(baseUrl, "/api/v1/ordens-servico/$osId", cookieValue)
            if (response.statusCode == 401) return OrdemDetailResult.Unauthorized
            if (response.statusCode == 404) return OrdemDetailResult.NotFound
            if (response.statusCode !in 200..299) return OrdemDetailResult.Error

            val json = JSONObject(response.body)
            val ativoJson = json.optJSONObject("ativo") ?: JSONObject()

            val checklistJson = json.optJSONArray("checklist")
            val checklist = mutableListOf<OrdemChecklistItem>()
            if (checklistJson != null) {
                for (i in 0 until checklistJson.length()) {
                    val row = checklistJson.optJSONObject(i) ?: continue
                    checklist.add(
                        OrdemChecklistItem(
                            item = row.optString("item", ""),
                            concluido = row.optBoolean("concluido", false),
                            observacao = row.optString("observacao", "").ifBlank { null },
                            usuario = row.optString("usuario", "").ifBlank { null }
                        )
                    )
                }
            }

            val anexosJson = json.optJSONArray("anexos")
            val anexos = mutableListOf<OrdemAnexoItem>()
            if (anexosJson != null) {
                for (i in 0 until anexosJson.length()) {
                    val row = anexosJson.optJSONObject(i) ?: continue
                    anexos.add(
                        OrdemAnexoItem(
                            nomeOriginal = row.optString("nome_original", ""),
                            arquivoPath = row.optString("arquivo_path", ""),
                            usuario = row.optString("usuario", "").ifBlank { null }
                        )
                    )
                }
            }

            val laudoJson = json.optJSONObject("laudo")
            val laudoTexto = laudoJson?.optString("conteudo", "")?.ifBlank { null }

            OrdemDetailResult.Success(
                OrdemDetail(
                    id = json.optInt("id", 0),
                    numeroOs = json.optString("numero_os", ""),
                    ativoNome = ativoJson.optString("nome", "").ifBlank { null },
                    ativoPatrimonio = ativoJson.optString("numero_patrimonio", "").ifBlank { null },
                    descricaoProblema = json.optString("descricao_problema", ""),
                    prioridade = json.optString("prioridade", ""),
                    status = json.optString("status", ""),
                    atrasada = json.optBoolean("atrasada", false),
                    tecnico = json.optString("tecnico", "").ifBlank { null },
                    usuarioAbertura = json.optString("usuario_abertura", "").ifBlank { null },
                    checklist = checklist,
                    anexos = anexos,
                    laudo = laudoTexto
                )
            )
        } catch (_: Exception) {
            OrdemDetailResult.Error
        }
    }
}
