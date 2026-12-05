package com.homeradar.core.model

import kotlinx.serialization.KSerializer
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.descriptors.SerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonDecoder

/**
 * Where lenient decoding reports the rows it had to drop. `:core` has no Android
 * dependency, so the app installs a sink that forwards to Logcat; tests install
 * their own to assert on it.
 */
object DecodeLog {
    @Volatile
    var sink: (String) -> Unit = { System.err.println("HomeRadar decode: $it") }

    fun dropped(what: String, reason: String?) = sink("dropped bad $what row: ${reason ?: "unknown"}")
}

/**
 * Decodes a JSON array element by element. A row that is null, the wrong type,
 * or missing a required field is logged and dropped instead of failing the whole
 * frame (MOB-10).
 */
abstract class LenientListSerializer<T : Any>(
    private val element: KSerializer<T>,
    private val label: String,
) : KSerializer<List<T>> {
    private val delegate = ListSerializer(element)
    override val descriptor: SerialDescriptor = delegate.descriptor

    override fun serialize(encoder: Encoder, value: List<T>) = delegate.serialize(encoder, value)

    override fun deserialize(decoder: Decoder): List<T> {
        val jsonDecoder = decoder as? JsonDecoder ?: return delegate.deserialize(decoder)
        val array = runCatching { jsonDecoder.decodeJsonElement() as? JsonArray }.getOrNull()
            ?: return emptyList()
        return array.mapNotNull { row ->
            try {
                jsonDecoder.json.decodeFromJsonElement(element, row)
            } catch (e: Exception) {
                DecodeLog.dropped(label, e.message?.take(120))
                null
            }
        }
    }
}

object DeviceListSerializer : LenientListSerializer<Device>(Device.serializer(), "device")
object AlertListSerializer : LenientListSerializer<Alert>(Alert.serializer(), "alert")
