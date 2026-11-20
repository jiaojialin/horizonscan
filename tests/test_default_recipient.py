"""The default summary recipient: set in Settings, offered by the topic assistant and the form."""
import pytest
import yaml
from dash import no_update

from horizonscan import profile_assistant as pa
from horizonscan.notify.recipient import clear_default_recipient, get_default_recipient, set_default_recipient

EMPTY = {"messages": [], "calls": 0, "draft": ""}


def test_set_change_and_remove_the_default():
    assert get_default_recipient() is None
    assert set_default_recipient("  me@example.com ") == "me@example.com"
    assert get_default_recipient() == "me@example.com"
    set_default_recipient("other@example.org")
    assert get_default_recipient() == "other@example.org"
    clear_default_recipient()
    assert get_default_recipient() is None
    clear_default_recipient()  # removing twice is fine


@pytest.mark.parametrize("bad", ["", "   ", "not-an-email", "a@b"])
def test_a_bad_default_is_refused(bad):
    with pytest.raises(ValueError):
        set_default_recipient(bad)
    assert get_default_recipient() is None


def test_settings_save_and_remove_messages():
    from horizonscan.web.pages.setup import recipient_action

    msg, status, value, remove_disabled = recipient_action("save-default-recipient", "me@example.com")
    assert "Saved" in str(msg) and "keep their own address" in str(msg)
    assert "me@example.com" in str(status) and value == "me@example.com" and remove_disabled is False

    msg, status, value, _ = recipient_action("save-default-recipient", "nope")
    assert "Not saved" in str(msg) and status is no_update and value is no_update
    assert get_default_recipient() == "me@example.com"  # a bad address leaves the default as it was

    msg, status, value, remove_disabled = recipient_action("remove-default-recipient", None)
    assert "Removed" in str(msg) and "No default" in str(status) and value == "" and remove_disabled is True
    assert get_default_recipient() is None


def test_with_the_default_picked_the_assistant_does_not_ask(fake_llm):
    """The fake assistant asks when no address is in the chat; the picked default counts as one."""
    from horizonscan.web.pages.profiles import chat_turn

    set_default_recipient("team@example.org")
    store, log, status, draft, *_ = chat_turn("chat-send", "Track cloud agents. Weekly.", EMPTY, "default", "")
    assert "Draft ready" in str(status)
    assert yaml.safe_load(draft)["notify"] == "team@example.org"  # code puts the pick in, whatever the model wrote
    assert "picked above the chat" in str(status)


def test_another_address_is_used_instead_of_the_default(fake_llm):
    from horizonscan.web.pages.profiles import chat_turn

    set_default_recipient("team@example.org")
    *_, status, draft, _box, _ = chat_turn("chat-send", "Track cloud agents.", EMPTY, "other", "solo@example.net")
    assert yaml.safe_load(draft)["notify"] == "solo@example.net"


def test_no_default_and_no_address_still_asks(fake_llm):
    from horizonscan.web.pages.profiles import chat_turn

    _, log, status, *_ = chat_turn("chat-send", "Track cloud agents. Weekly.", EMPTY, "other", "")
    assert "has a question" in str(status) and "email" in str(log).lower()


def test_a_bad_other_address_is_not_sent(fake_llm):
    from horizonscan.web.pages.profiles import chat_turn

    store, log, status, draft, box, _ = chat_turn("chat-send", "Track cloud agents.", EMPTY, "other", "oops")
    assert "does not look like an email address" in str(status)
    assert store is no_update and box is no_update and draft is no_update  # the message stays in the box
    assert fake_llm.fake.calls == []  # nothing reached the assistant


def test_default_removed_after_the_page_opened(fake_llm):
    from horizonscan.web.pages.profiles import chat_turn

    *_, status, _draft, box, _ = chat_turn("chat-send", "Track cloud agents.", EMPTY, "default", "")
    assert "removed in Settings" in str(status) and box is no_update


def test_changing_the_pick_updates_the_draft_notify_line():
    from horizonscan.web.pages.profiles import with_notify

    text = "id: a-topic\nname: A\nnotify: old@example.com\nschedule_on: true\n"
    assert with_notify(text, "new@example.com") == text.replace("old@", "new@")
    assert with_notify(text, "old@example.com") is no_update  # already that address
    assert with_notify("id: a-topic\nname: A\n", "x@example.com").endswith("notify: x@example.com\n")
    assert with_notify("", "x@example.com") is no_update  # no draft yet
    assert with_notify("id: [broken", "x@example.com") is no_update  # leave a broken draft to the check
    assert with_notify(text, None) is no_update  # empty pick: leave the draft as it is


def test_an_open_topic_shows_its_own_address():
    from horizonscan.web.pages.profiles import notify_pick_for

    assert notify_pick_for("me@example.com") == ("other", "me@example.com")
    set_default_recipient("me@example.com")
    assert notify_pick_for("me@example.com") == ("default", "")
    assert notify_pick_for("else@example.com") == ("other", "else@example.com")
    assert notify_pick_for(None) == ("other", "")


def test_pages_offer_the_default():
    from horizonscan.web.pages import profiles, setup

    assert "The default" not in str(profiles.layout())
    set_default_recipient("me@example.com")
    page = str(profiles.layout())
    assert "The default, me@example.com" in page and "Another address" in page
    assert "me@example.com" in str(setup.layout())


def test_state_notify_overrides_a_model_that_ignores_it():
    state = pa.ChatState(notify="pick@example.com")
    fixed, notes = pa.enforce_rules("id: x\nnotify: model@example.com\n", state)
    assert yaml.safe_load(fixed)["notify"] == "pick@example.com" and notes
    same, none = pa.enforce_rules("id: x\nnotify: pick@example.com\n", state)
    assert none == []


def test_with_notify_quotes_and_never_treats_the_address_as_a_regex():
    from horizonscan.web.pages.profiles import with_notify

    text = "id: a-topic\nnotify: old@example.com\nname: A\n"
    odd = "a\\1b@example.com"  # a backslash would be a backreference in a re.sub replacement string
    out = with_notify(text, odd)
    assert yaml.safe_load(out)["notify"] == odd and yaml.safe_load(out)["name"] == "A"
    quoted = with_notify(text, "*star@example.com")  # a leading YAML indicator needs quotes
    assert yaml.safe_load(quoted)["notify"] == "*star@example.com"
    folded = "id: a-topic\nnotify:\n  old@example.com\nname: A\n"  # a value on the next line goes too
    out = with_notify(folded, "new@example.com")
    assert yaml.safe_load(out) == {"id": "a-topic", "notify": "new@example.com", "name": "A"}


def test_a_bad_address_in_the_pick_is_said_at_once():
    from horizonscan.web.pages.profiles import notify_draft_update

    text = "id: a-topic\nnotify: old@example.com\n"
    draft, note = notify_draft_update("other", "nope@", text)
    assert draft is no_update and "does not look like an email address" in str(note)
    draft, note = notify_draft_update("other", "new@example.com", text)
    assert "new@example.com" in draft and "Not saved yet" in str(note)
    assert notify_draft_update("other", "", text) == (no_update, no_update)  # empty: the assistant will ask


def test_the_pick_follows_settings_changed_after_the_page_opened():
    from horizonscan.web.pages.profiles import notify_pick_children, stale_pick

    def parts(children):
        radio, box = children[1].children
        return radio, box

    # No default when the page opened, one saved since: a fresh pick offers it, visibly.
    radio, box = parts(notify_pick_children("me@example.com"))
    assert radio.value == "default" and radio.style == {} and box.disabled is True
    assert [o["value"] for o in radio.options] == ["default", "other"]
    # Asked for "default" but there is none: the box is open and the choice is not hidden on "default".
    radio, box = parts(notify_pick_children(None, "default"))
    assert radio.value == "other" and box.disabled is False and [o["value"] for o in radio.options] == ["other"]
    # Default removed after the page opened: Send redraws the pick with the box open, keeping what was typed.
    radio, box = parts(stale_pick("default", "typed@example.com"))
    assert radio.value == "other" and box.disabled is False and box.value == "typed@example.com"
    set_default_recipient("me@example.com")
    assert stale_pick("default", "") is no_update
    assert stale_pick("other", "x@example.com") is no_update
