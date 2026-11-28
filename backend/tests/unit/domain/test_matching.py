from uuid import UUID

from app.domain.matching import MatchCandidate, MatchStatus, decide, score


def _cand(idx: int, label: str, *keys: str) -> MatchCandidate:
    return MatchCandidate(id=UUID(int=idx), label=label, keys=(label, *keys))


def test_matching_near_duplicates() -> None:
    parties = [
        _cand(1, "Ram Agarwal", "Ram Agarwal (Station Road)"),
        _cand(2, "Ram Agrawal", "Ram Agrawal (Gandhi Chowk)"),
        _cand(3, "Ram Agarwal Traders", "Ram Agarwal Traders (Mandi)"),
        _cand(4, "Shyam Agarwal", "Shyam Agarwal (Sadar Bazaar)"),
    ]
    ram_dec = decide(
        score("ram agarwal", parties), unique_min=88.0, margin_min=6.0, option_min=60.0
    )
    assert ram_dec.status == MatchStatus.AMBIGUOUS
    assert len(ram_dec.options) >= 2

    shyam_dec = decide(
        score("shyam agarwal", parties), unique_min=88.0, margin_min=6.0, option_min=60.0
    )
    assert shyam_dec.status == MatchStatus.UNIQUE
    assert shyam_dec.best is not None and shyam_dec.best.candidate.label == "Shyam Agarwal"


def test_matching_rice_and_chana_dal() -> None:
    products = [
        _cand(10, "Rice Basmati", "chawal"),
        _cand(11, "Rice Kolam", "chawal"),
        _cand(12, "Rice Sona Masoori", "chawal"),
        _cand(13, "Chana Dal", "chana daal"),
        _cand(14, "Kabuli Chana", "chhole", "chole"),
    ]
    rice_dec = decide(score("chawal", products), unique_min=88.0, margin_min=6.0, option_min=60.0)
    assert rice_dec.status == MatchStatus.AMBIGUOUS

    chana_dec = decide(
        score("chana dal", products), unique_min=88.0, margin_min=6.0, option_min=60.0
    )
    assert chana_dec.status == MatchStatus.UNIQUE
    assert chana_dec.best is not None and chana_dec.best.candidate.label == "Chana Dal"
