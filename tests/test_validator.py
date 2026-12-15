import re
from vera.validator import ValCtx, validate

VOCAB = set(re.findall(r"[a-z]+", "meera lajpat nagar delhi jida fluoride varnish recall dental clinic priya"))


def ctx(**kw):
    base = dict(allowed_numbers={"50", "12", "299", "7"}, vocab=VOCAB, taboos=["guaranteed", "miracle"], lang="en",
                cta="binary_yes_no", is_first=True, prev_norms=set(), customer_facing=False)
    base.update(kw)
    return ValCtx(**base)


GOOD = "Dr. Meera, your calls are down 50% over the last 7d. Want me to check what changed?"


def test_good_passes():
    assert validate(GOOD, ctx()) == []


def test_fabricated_number():
    assert any("number not in context: 73" in e for e in validate(GOOD.replace("50", "73"), ctx()))


def test_price_and_date_numbers_must_exist():
    assert validate("Dr. Meera, cleaning at 299 now. Want it?", ctx()) == []
    assert validate("Dr. Meera, cleaning at 399 now. Want it?", ctx())


def test_unknown_name():
    assert any("name/word" in e for e in validate("Dr. Meera, Apollo opened nearby. Want a plan?", ctx()))


def test_taboo():
    assert any("taboo" in e for e in validate("Dr. Meera, a miracle fix for calls. Want it?", ctx()))


def test_url_blocked():
    assert "contains URL" in validate(GOOD + " See www.example.com", ctx())


def test_one_cta_and_last():
    assert any("more than one" in e for e in validate("Dr. Meera, calls fell. Want a fix? Or a call?", ctx()))
    assert any("not the last" in e for e in validate("Want a fix? Dr. Meera, calls fell 50%.", ctx()))
    assert validate("Dr. Meera, calls fell 50%. Want a fix?", ctx(cta="none"))   # question when cta none


def test_language():
    assert any("expected English" in e for e in validate("Dr. Meera, aapke calls kam hain aur aap kya karein?", ctx()))
    assert any("expected Hindi" in e for e in validate(GOOD, ctx(lang="mix")))
    assert validate("Dr. Meera, aapke calls 50% down hain. Kahein toh main dekh lun?", ctx(lang="mix")) == []


def test_repeat_and_reintro():
    from vera.util import norm_text
    assert any("repeat" in e for e in validate(GOOD, ctx(prev_norms={norm_text(GOOD)})))
    assert any("re-intro" in e for e in validate("Hi, this is Vera. " + GOOD, ctx(is_first=False)))
    assert validate("Hi, Vera here. " + GOOD, ctx(is_first=True)) == []


def test_customer_neutrality_and_no_vera():
    c = ctx(customer_facing=True, vocab=VOCAB | {"priya"})
    assert any("assumption" in e for e in validate("Hi Priya, since you are overweight, want a slot?", c))
    assert any("Vera" in e for e in validate("Hi Priya, Vera here. Want a slot?", c))
    assert any("urgency" in e for e in validate("Hi Priya, hurry, last chance. Want a slot?", c))


def test_source_and_anchor_required():
    c = ctx(must_include=["jidaoct2026p14"], key_tokens=["50%"], allowed_numbers={"50", "2026", "14"})
    assert any("source" in e for e in validate(GOOD, c))
    assert validate("Dr. Meera, JIDA Oct 2026, p.14 shows calls down 50%. Want it?", c) == []
    assert any("anchor" in e for e in validate("Dr. Meera, quick idea for you. Want it?", ctx(key_tokens=["50%"])))
