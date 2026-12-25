package com.homeradar.core

import com.homeradar.core.net.ErrorContext
import com.homeradar.core.net.HomeRadarApiException
import com.homeradar.core.net.TIMEOUT_MESSAGE
import com.homeradar.core.net.UNREACHABLE_MESSAGE
import com.homeradar.core.net.friendlyErrorMessage
import com.homeradar.core.net.hostOfAddress
import com.homeradar.core.net.isFrameStale
import com.homeradar.core.net.isPrivateLanHost
import com.homeradar.core.net.needsCleartextConfirmation
import com.homeradar.core.net.parseApiDetail
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException

class SafetyAndErrorsTest {

    @Test
    fun `private hosts are accepted`() {
        listOf(
            "192.168.1.20", "10.0.0.5", "172.16.0.1", "172.31.255.255", "169.254.1.1", "127.0.0.1",
            "localhost", "homeradar.local", "HomeRadar.LOCAL.", "homeradar", "::1", "fe80::1", "fe80::1%wlan0",
            "fd12:3456::1", "fc00::1",
        ).forEach { assertTrue(isPrivateLanHost(it), it) }
    }

    @Test
    fun `public and malformed hosts are rejected`() {
        listOf(
            "8.8.8.8", "172.32.0.1", "172.15.0.1", "192.169.1.1", "11.0.0.1", "example.com", "my.home.example.org",
            "2001:db8::1", "300.1.1.1", "1.2.3", "", "192.168.1.1.5",
        ).forEach { assertFalse(isPrivateLanHost(it), it) }
    }

    @Test
    fun `hostOfAddress strips scheme port path and brackets`() {
        assertEquals("192.168.1.20", hostOfAddress("192.168.1.20:8000"))
        assertEquals("homeradar.local", hostOfAddress("http://homeradar.local:8000/x"))
        assertEquals("fe80::1", hostOfAddress("http://[fe80::1]:8000"))
        assertEquals("example.com", hostOfAddress("https://user:pw@example.com/path"))
    }

    @Test
    fun `cleartext confirmation only for public http hosts`() {
        assertFalse(needsCleartextConfirmation("192.168.1.20:8000"))
        assertTrue(needsCleartextConfirmation("example.com:8000"))
        assertTrue(needsCleartextConfirmation("http://8.8.8.8"))
        assertFalse(needsCleartextConfirmation("https://example.com"))
    }

    @Test
    fun `fastapi detail string and list are parsed`() {
        assertEquals("Device not found", parseApiDetail("""{"detail":"Device not found"}"""))
        assertEquals(
            "Use a 24-hour time like 21:00.",
            parseApiDetail("""{"detail":[{"msg":"Value error, Use a 24-hour time like 21:00.","loc":["body","block_start"]}]}"""),
        )
        assertNull(parseApiDetail("<html>502</html>"))
        assertNull(parseApiDetail(""))
        assertNull(parseApiDetail("""{"detail":{"a":1}}"""))
    }

    @Test
    fun `friendly messages by cause`() {
        assertEquals(UNREACHABLE_MESSAGE, friendlyErrorMessage(UnknownHostException("x")))
        assertEquals(UNREACHABLE_MESSAGE, friendlyErrorMessage(RuntimeException("wrap", ConnectException("refused"))))
        assertEquals(TIMEOUT_MESSAGE, friendlyErrorMessage(SocketTimeoutException()))
        assertTrue(friendlyErrorMessage(HomeRadarApiException(400, """{"detail":"Invalid"}"""), ErrorContext.PAIRING)
            .contains("Five wrong tries pause pairing for 5 minutes"))
        assertTrue(friendlyErrorMessage(HomeRadarApiException(401, "")).contains("Pair it again"))
        assertEquals(
            "Use a 24-hour time like 21:00.",
            friendlyErrorMessage(HomeRadarApiException(422, """{"detail":[{"msg":"Value error, Use a 24-hour time like 21:00."}]}""")),
        )
        assertTrue(friendlyErrorMessage(HomeRadarApiException(429, "")).contains("Too many tries"))
        assertTrue(friendlyErrorMessage(HomeRadarApiException(503, "")).contains("problem"))
        assertEquals("Something went wrong. Try again in a moment.", friendlyErrorMessage(IllegalStateException("boom")))
    }

    @Test
    fun `dns upstream lists need literal IPs`() {
        assertTrue(com.homeradar.core.net.isValidUpstreamList("1.1.1.1,1.0.0.1"))
        assertTrue(com.homeradar.core.net.isValidUpstreamList("8.8.8.8, 2001:4860:4860::8888"))
        assertFalse(com.homeradar.core.net.isValidUpstreamList("dns.google"))
        assertFalse(com.homeradar.core.net.isValidUpstreamList("1.1.1.1,"))
        assertFalse(com.homeradar.core.net.isValidUpstreamList("999.1.1.1"))
    }

    @Test
    fun `frames older than the threshold are stale`() {
        assertFalse(isFrameStale(lastActivityMillis = 1_000, nowMillis = 10_999))
        assertTrue(isFrameStale(lastActivityMillis = 1_000, nowMillis = 11_001))
    }

    @Test
    fun `host parsing matches what OkHttp will actually connect to`() {
        assertEquals("evil.com", hostOfAddress("http://evil.com\\@192.168.1.1"))
        assertEquals("evil.com", hostOfAddress("evil.com/?next=http://192.168.1.1"))
        assertEquals("evil.com", hostOfAddress("http://192.168.1.1@evil.com"))
        assertFalse(isPrivateLanHost(hostOfAddress("evil.com/redirect://192.168.1.1")))
    }
}
