"""Build prompt 12, Part C: the smoke tool prices the fallback model's calls (--fallback-price-in/out, else the seed
row, else "fallback calls not priced"), and --batch ends with the read model's cost, the fallback model's cost and
their total. Fake readers only: nothing is sent, no key is read."""
import pytest

from modules.ai.ai_key import FakeKeyStore
from modules.ai.ports import SEED_PRICES, InMemoryPrices, Price, cost_millicents
from modules.ai.provider import FakeProvider
from tests.ai.test_ai_test_set_fixes import NO_LINES, STATEMENT_HEADER, batch_folder, reply
from tools import ai_smoke_read

READ_PRICE, FALLBACK_PRICE = Price(100, 500), Price(2_000, 9_000)


def run(tmp_path, monkeypatch, capsys, readers, extra, *, provider="openai", batch=True):
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: FakeKeyStore("k-1"))
    monkeypatch.setattr(ai_smoke_read, "_reader", lambda args, store, model: readers[model])
    if batch:
        folder, out = batch_folder(tmp_path), tmp_path / "out"
        for name in ("statement_03_card.pdf", "w9_lincoln.png", "ticket_03_ready_mix.jpg"):
            (folder / name).unlink()
        target = ["--batch", str(folder), "--out", str(out)]
    else:
        bill = tmp_path / "made_up.pdf"
        bill.write_bytes(b"%PDF-1.4 made up")
        target = [str(bill)]
    code = ai_smoke_read.main(["--test-data-only", "--provider", provider, "--model", "cheap-1", *extra, *target])
    return code, capsys.readouterr().out


def refused_then_read(strong="strong-1"):
    return {"cheap-1": FakeProvider(["not json", "not json"]), strong: FakeProvider([reply()])}


def mc(price, calls=1):
    return calls * cost_millicents(price, 1000, 200)      # a fake call uses 1000 in, 200 out


def cents(millicents):
    return f"{millicents / 1000:.3f} cents."


def test_the_batch_summary_shows_each_models_cost_and_the_total(tmp_path, monkeypatch, capsys):
    _, out = run(tmp_path, monkeypatch, capsys, refused_then_read(),
                 ["--price-in", "100", "--price-out", "500", "--fallback-model", "strong-1",
                  "--fallback-price-in", "2000", "--fallback-price-out", "9000"])
    read, fallback = mc(READ_PRICE, 2), mc(FALLBACK_PRICE)
    lines = out.splitlines()[-3:]
    assert lines == [f"Read model cheap-1: {cents(read)}", f"Fallback model strong-1: {cents(fallback)}",
                     f"Total: {cents(read + fallback)}"]


def test_without_fallback_prices_the_seed_row_prices_the_fallback_calls(tmp_path, monkeypatch, capsys):
    _, out = run(tmp_path, monkeypatch, capsys, refused_then_read("gpt-6.1-sol"),
                 ["--price-in", "100", "--price-out", "500", "--fallback-model", "gpt-6.1-sol"])
    fallback = mc(SEED_PRICES[("openai", "gpt-6.1-sol")])
    assert f"Fallback model gpt-6.1-sol: {cents(fallback)}" in out
    assert f"Total: {cents(mc(READ_PRICE, 2) + fallback)}" in out


def test_a_local_agents_fallback_uses_its_apis_seed_row(monkeypatch):
    args = ai_smoke_read._arguments(["--provider", "claude-code-local", "--fallback-model", "claude-sonnet-5-5"])
    price, seed = ai_smoke_read._fallback_price(args), SEED_PRICES[("claude", "claude-sonnet-5-5")]
    assert (price.input_cents_per_million, price.output_cents_per_million) == \
        (seed.input_cents_per_million, seed.output_cents_per_million)


def test_a_fallback_call_too_long_for_its_seed_row_is_not_priced(tmp_path, monkeypatch, capsys):
    """A seed row with a threshold and no long rates (prompt 12, Part A rule 3): the call over it has no price."""
    short_only = InMemoryPrices({("openai", "strong-1"): Price(2_000, 9_000, long_prompt_over_tokens=500)})
    monkeypatch.setattr(ai_smoke_read.InMemoryPrices, "seeded", classmethod(lambda cls: short_only))
    _, out = run(tmp_path, monkeypatch, capsys, refused_then_read(),
                 ["--price-in", "100", "--price-out", "500", "--fallback-model", "strong-1"])
    assert "Fallback model strong-1: fallback calls not priced." in out
    assert out.splitlines()[-1] == "Total: not known (fallback calls not priced)."


def test_statement_calls_count_in_the_read_models_cost(tmp_path, monkeypatch, capsys):
    readers = {"cheap-1": FakeProvider([reply(), STATEMENT_HEADER, NO_LINES])}
    monkeypatch.setattr(ai_smoke_read, "AiKeyStore", lambda credentials, ref: FakeKeyStore("k-1"))
    monkeypatch.setattr(ai_smoke_read, "_reader", lambda args, store, model: readers[model])
    folder, out = batch_folder(tmp_path), tmp_path / "out"
    for name in ("w9_lincoln.png", "ticket_03_ready_mix.jpg"):
        (folder / name).unlink()
    ai_smoke_read.main(["--test-data-only", "--provider", "openai", "--model", "cheap-1", "--price-in", "100",
                        "--price-out", "500", "--account-last4-map", "card=9031", "--batch", str(folder), "--out",
                        str(out)])
    assert capsys.readouterr().out.splitlines()[-1] == f"Total: {cents(mc(READ_PRICE, 3))}"   # 1 bill + 2 statement


def test_with_neither_the_fallback_calls_are_not_priced(tmp_path, monkeypatch, capsys):
    _, out = run(tmp_path, monkeypatch, capsys, refused_then_read(),
                 ["--price-in", "100", "--price-out", "500", "--fallback-model", "strong-1"])
    lines = out.splitlines()[-3:]
    assert lines == [f"Read model cheap-1: {cents(mc(READ_PRICE, 2))}",
                     "Fallback model strong-1: fallback calls not priced.",
                     "Total: not known (fallback calls not priced)."]


def test_an_unpriced_read_model_says_so_and_the_total_is_not_known(tmp_path, monkeypatch, capsys):
    _, out = run(tmp_path, monkeypatch, capsys, refused_then_read(), ["--fallback-model", "strong-1"])
    assert out.splitlines()[-3:] == ["Read model cheap-1: read calls not priced.",
                                     "Fallback model strong-1: fallback calls not priced.",
                                     "Total: not known (read calls not priced, fallback calls not priced)."]


def test_no_fallback_model_means_no_fallback_line(tmp_path, monkeypatch, capsys):
    _, out = run(tmp_path, monkeypatch, capsys, {"cheap-1": FakeProvider([reply()])},
                 ["--price-in", "100", "--price-out", "500"])
    assert out.splitlines()[-2:] == [f"Read model cheap-1: {cents(mc(READ_PRICE))}", f"Total: {cents(mc(READ_PRICE))}"]


def test_an_unused_fallback_costs_nothing(tmp_path, monkeypatch, capsys):
    readers = {"cheap-1": FakeProvider([reply()]), "strong-1": FakeProvider([])}
    _, out = run(tmp_path, monkeypatch, capsys, readers,
                 ["--price-in", "100", "--price-out", "500", "--fallback-model", "strong-1",
                  "--fallback-price-in", "2000", "--fallback-price-out", "9000"])
    assert "Fallback model strong-1: 0.000 cents." in out and f"Total: {cents(mc(READ_PRICE))}" in out


@pytest.mark.parametrize("extra, line", [
    (["--fallback-price-in", "2000", "--fallback-price-out", "9000"],
     f"Estimated cost: {cents(cost_millicents(FALLBACK_PRICE, 1000, 200))}"),
    ([], "Estimated cost: fallback calls not priced.")])
def test_a_single_files_fallback_read_prints_its_own_cost(tmp_path, monkeypatch, capsys, extra, line):
    code, out = run(tmp_path, monkeypatch, capsys, refused_then_read(),
                    ["--price-in", "100", "--price-out", "500", "--fallback-model", "strong-1", *extra], batch=False)
    after = out.split("Trying the fallback model strong-1.")[1]
    assert code == 0 and line in after
    before = out.split("Trying the fallback model strong-1.")[0]
    assert f"Estimated cost: {cents(cost_millicents(READ_PRICE, 2000, 400))}" in before
