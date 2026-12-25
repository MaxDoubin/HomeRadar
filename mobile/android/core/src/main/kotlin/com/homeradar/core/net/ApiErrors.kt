package com.homeradar.core.net

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.Json
import java.io.InterruptedIOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import javax.net.ssl.SSLException

/** Where an error happened, so a 400 can mean "bad pairing code" only while pairing. */
enum class ErrorContext { GENERAL, PAIRING }

const val UNREACHABLE_MESSAGE =
    "Can't reach your appliance. Check that this phone is on the same Wi-Fi and the address is right."
const val TIMEOUT_MESSAGE = "Your appliance took too long to answer. Try again in a moment."

private val lenientJson = Json { ignoreUnknownKeys = true; isLenient = true }

/**
 * Pulls the human text out of a FastAPI error body: `{"detail": "text"}` or
 * `{"detail": [{"msg": "...", "loc": [...]}]}`. Null when there is nothing usable.
 */
fun parseApiDetail(body: String?): String? {
    if (body.isNullOrBlank()) return null
    val detail = try {
        (lenientJson.parseToJsonElement(body) as? JsonObject)?.get("detail")
    } catch (_: Exception) {
        return null
    }
    return when (detail) {
        is JsonPrimitive -> detail.contentOrNull?.trim()?.takeIf { it.isNotEmpty() }
        is JsonArray -> detail.mapNotNull { item ->
            val obj = item as? JsonObject ?: return@mapNotNull (item as? JsonPrimitive)?.contentOrNull
            val msg = (obj["msg"] as? JsonPrimitive)?.contentOrNull ?: return@mapNotNull null
            // Pydantic prefixes custom validator text with "Value error, ".
            msg.removePrefix("Value error, ").trim()
        }.filter { it.isNotEmpty() }.distinct().joinToString(" ").takeIf { it.isNotEmpty() }
        else -> null
    }
}

/** Calm, household-friendly text for any failure the apps can hit. */
fun friendlyErrorMessage(error: Throwable, context: ErrorContext = ErrorContext.GENERAL): String {
    if (error is HomeRadarApiException) return friendlyHttpMessage(error.code, error.bodyText, context)
    var cause: Throwable? = error
    while (cause != null) {
        when (cause) {
            is SocketTimeoutException, is InterruptedIOException -> return TIMEOUT_MESSAGE
            is UnknownHostException, is ConnectException, is NoRouteToHostException -> return UNREACHABLE_MESSAGE
            is SSLException -> return "A secure connection couldn't be made. Check the address and try again."
            is java.net.UnknownServiceException ->
                return "Android blocked a plain-HTTP connection to that address. Use your appliance's local address."
        }
        cause = cause.cause?.takeIf { it !== cause }
    }
    if (error is IllegalArgumentException) return "That address doesn't look right. Try something like 192.168.1.20:8000."
    return "Something went wrong. Try again in a moment."
}

fun friendlyHttpMessage(code: Int, body: String?, context: ErrorContext = ErrorContext.GENERAL): String {
    val detail = parseApiDetail(body)
    return when {
        code == 400 && context == ErrorContext.PAIRING ->
            "That code didn't work. It may have expired or been mistyped. " +
                "Show a fresh code on your appliance and try again. Five wrong tries pause pairing for 5 minutes."
        code == 400 -> detail ?: "The appliance didn't accept that request."
        code == 401 -> "This phone isn't paired with the appliance anymore. Pair it again."
        code == 403 -> "The appliance refused this request."
        code == 404 -> detail ?: "The appliance doesn't have that item anymore."
        code == 422 -> detail ?: "Some of that input isn't valid. Check it and try again."
        code == 429 -> "Too many tries. Wait a few minutes, then try again."
        code in 500..599 -> "The appliance ran into a problem. Try again in a moment."
        else -> detail ?: "Something went wrong (error $code). Try again in a moment."
    }
}
