package com.planet.patrimonio.mobile.data.network

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class ApiResponse(
    val statusCode: Int,
    val body: String
)

class ApiHttpClient(private val sessionStore: AuthSessionStore) {

    fun get(baseUrl: String, path: String, cookieValue: String? = null): ApiResponse {
        return execute(baseUrl, path, "GET", null, cookieValue, allowRefreshRetry = true)
    }

    fun postJson(baseUrl: String, path: String, body: String, cookieValue: String? = null): ApiResponse {
        return execute(baseUrl, path, "POST", body, cookieValue, allowRefreshRetry = true)
    }

    fun bootstrapApiSession(baseUrl: String, cookieValue: String): Boolean {
        val response = execute(
            baseUrl = baseUrl,
            path = "/api/v1/session-token",
            method = "POST",
            body = "{}",
            cookieValue = cookieValue,
            allowRefreshRetry = false
        )
        if (response.statusCode !in 200..299) return false
        return try {
            val json = JSONObject(response.body)
            val access = json.optString("token", "")
            val refresh = json.optString("refresh_token", "")
            if (access.isBlank()) return false
            sessionStore.saveTokens(access, refresh)
            true
        } catch (_: Exception) {
            false
        }
    }

    fun logout(baseUrl: String, cookieValue: String? = null): Boolean {
        val refreshToken = sessionStore.getRefreshToken()
        val response = if (!refreshToken.isNullOrBlank()) {
            request(
                baseUrl = baseUrl,
                path = "/api/v1/logout",
                method = "POST",
                body = JSONObject().put("refresh_token", refreshToken).toString(),
                cookieValue = cookieValue
            )
        } else {
            ApiResponse(200, "")
        }
        sessionStore.clear()
        return response.statusCode in 200..299
    }

    private fun execute(
        baseUrl: String,
        path: String,
        method: String,
        body: String?,
        cookieValue: String?,
        allowRefreshRetry: Boolean
    ): ApiResponse {
        val initial = request(baseUrl, path, method, body, cookieValue)
        if (initial.statusCode != 401 || !allowRefreshRetry) return initial

        val refreshToken = sessionStore.getRefreshToken() ?: return initial
        val refreshed = refreshAccessToken(baseUrl, refreshToken)
        if (!refreshed) return initial

        return request(baseUrl, path, method, body, cookieValue)
    }

    private fun refreshAccessToken(baseUrl: String, refreshToken: String): Boolean {
        val response = request(
            baseUrl = baseUrl,
            path = "/api/v1/refresh",
            method = "POST",
            body = JSONObject().put("refresh_token", refreshToken).toString(),
            cookieValue = null
        )
        if (response.statusCode !in 200..299) {
            if (response.statusCode == 401) {
                sessionStore.clear()
            }
            return false
        }

        return try {
            val payload = JSONObject(response.body)
            val accessToken = payload.optString("token", "")
            val newRefreshToken = payload.optString("refresh_token", "")
            if (accessToken.isBlank()) {
                sessionStore.clear()
                false
            } else {
                sessionStore.saveTokens(accessToken, newRefreshToken)
                true
            }
        } catch (_: Exception) {
            false
        }
    }

    private fun request(
        baseUrl: String,
        path: String,
        method: String,
        body: String?,
        cookieValue: String?
    ): ApiResponse {
        val url = URL("$baseUrl$path")
        var connection: HttpURLConnection? = null
        return try {
            connection = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = method
                connectTimeout = 10000
                readTimeout = 10000
                setRequestProperty("Accept", "application/json")

                val accessToken = sessionStore.getAccessToken()
                if (!accessToken.isNullOrBlank()) {
                    setRequestProperty("Authorization", "Bearer $accessToken")
                }
                if (!cookieValue.isNullOrBlank()) {
                    setRequestProperty("Cookie", cookieValue)
                }

                if (body != null) {
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json")
                    outputStream.use { it.write(body.toByteArray()) }
                }
            }

            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else (connection.errorStream ?: connection.inputStream)
            val payload = stream?.bufferedReader()?.use { it.readText() } ?: ""
            ApiResponse(code, payload)
        } catch (_: Exception) {
            ApiResponse(0, "")
        } finally {
            connection?.disconnect()
        }
    }
}
