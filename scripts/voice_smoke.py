"""Optional paid Sarvam TTS smoke check; run explicitly after setting SARVAM_API_KEY."""

from sakhi_genai.voice.text_to_speech import SarvamTextToSpeech


def main() -> None:
    audio = SarvamTextToSpeech().synthesize(
        "నమస్కారం. మీ వ్యాపార నమోదు సిద్ధంగా ఉంది. నమోదు చేయాలా?", language="te-IN")
    with open("sakhi_voice_smoke.wav", "wb") as output:
        output.write(audio.audio)
    print("Wrote sakhi_voice_smoke.wav")


if __name__ == "__main__":
    main()
