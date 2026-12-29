// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
package ai.miniskydive.app

import ai.miniskydive.app.brain.AgentSettings
import ai.miniskydive.app.brain.OpenAICompatibleClient
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class OpenAICompatibleClientTest {
    @Test
    fun transcribeWavStripsAsrMetadataFromJsonAndPlainText() {
        val responses = listOf(
            """{"text":"language Chinese<asr_text>打开终端</asr_text>"}""",
            "<|zh|><|NEUTRAL|><|Speech|><|woitn|>打开终端",
        )
        for (body in responses) {
            val client = OpenAICompatibleClient(recordingHttpClient(mutableListOf(), body))
            assertEquals("打开终端", client.transcribeWav(AgentSettings(), byteArrayOf(1, 2, 3)))
        }
    }

    @Test
    fun transcribeWavUsesOnlyIndependentAsrKey() {
        val requests = mutableListOf<Request>()
        val client = OpenAICompatibleClient(recordingHttpClient(requests))

        val text = client.transcribeWav(
            AgentSettings(
                llmApiKey = "dummy-llm-key",
                asrApiKey = "  dummy-asr-key  ",
            ),
            byteArrayOf(1, 2, 3),
        )

        assertEquals("ok", text)
        assertEquals("Bearer dummy-asr-key", requests.single().header("Authorization"))
    }

    @Test
    fun transcribeWavDoesNotFallBackToLlmKey() {
        val requests = mutableListOf<Request>()
        val client = OpenAICompatibleClient(recordingHttpClient(requests))

        client.transcribeWav(
            AgentSettings(
                llmApiKey = "dummy-llm-key",
                asrApiKey = "   ",
            ),
            byteArrayOf(1, 2, 3),
        )

        assertNull(requests.single().header("Authorization"))
    }

    private fun recordingHttpClient(requests: MutableList<Request>, body: String = """{"text":"ok"}"""): OkHttpClient =
        OkHttpClient.Builder()
            .addInterceptor { chain ->
                requests.add(chain.request())
                Response.Builder()
                    .request(chain.request())
                    .protocol(Protocol.HTTP_1_1)
                    .code(200)
                    .message("OK")
                    .body(body.toResponseBody("application/json".toMediaType()))
                    .build()
            }
            .build()
}
