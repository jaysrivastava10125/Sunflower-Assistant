from sunflower_voice_brain.wake import is_sleep_phrase, match_wake_phrase


def test_match_wake_phrase_basic_and_variants():
    for phrase in (
        "hey sunflower",
        "Hey Sunflower",
        "Hey, sunflower!",
        "hey sun flower",
        "हे सनफ्लावर",
    ):
        matched, trailing = match_wake_phrase(phrase)
        assert matched is True, f"Expected match for {phrase!r}"
        assert trailing == ""


def test_match_wake_phrase_rejects_partial_or_other_greetings():
    for phrase in ("sunflower", "hi sunflower", "ok sunflower", "okay sunflower"):
        matched, trailing = match_wake_phrase(phrase)
        assert matched is False, f"Did not expect match for {phrase!r}"
        assert trailing == ""


def test_match_wake_phrase_supports_custom_room_name():
    assert match_wake_phrase("Hey Friday, open YouTube", wake_name="friday") == (True, "open YouTube")
    assert match_wake_phrase("hey study room start notes", wake_name="study_room") == (True, "start notes")
    assert match_wake_phrase("Hey Jarvis", wake_name="jarvis-1") == (False, "")
    assert match_wake_phrase("Hey Jarvis 1", wake_name="jarvis-1") == (True, "")
    assert match_wake_phrase("Hey Sunflower", wake_name="friday") == (False, "")
    assert match_wake_phrase("friday", wake_name="friday") == (False, "")
    assert match_wake_phrase("hi friday", wake_name="friday") == (False, "")
    assert is_sleep_phrase("bye friday", wake_name="friday") is True


def test_match_wake_phrase_extracts_trailing_command():
    matched, trailing = match_wake_phrase("Hey Sunflower, open YouTube in Brave")
    assert matched is True
    assert trailing == "open YouTube in Brave"

    matched2, trailing2 = match_wake_phrase("Um hey sun flower search for recursion")
    assert matched2 is True
    assert trailing2 == "search for recursion"


def test_match_wake_phrase_ignores_unrelated_speech():
    for noise in (
        "hello how are you",
        "I bought a sunflower seed packet today",
        "hey siri set a timer",
        "",
    ):
        matched, trailing = match_wake_phrase(noise)
        assert matched is False, f"Did not expect match for {noise!r}"
        assert trailing == ""


def test_is_sleep_phrase():
    assert is_sleep_phrase("go to sleep") is True
    assert is_sleep_phrase("Sunflower go to sleep") is True
    assert is_sleep_phrase("bye sunflower") is True
    assert is_sleep_phrase("standby mode") is True
    assert is_sleep_phrase("open youtube") is False
