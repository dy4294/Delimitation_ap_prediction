"""T1.6 tests on small synthetic workbooks shaped like the real 2014 / 2024 files."""
import pandas as pd
import pytest

from delimitation.ingest_form20 import detect_year, ingest, normalise, parse_ac

META_19 = ["Constituency", "Polling station", "Village", "Mandal", "Mandal source", "Source"]
TAIL_19 = ["Total valid", "Rejected", "NOTA", "Total votes", "Form 20 page", "Total valid source"]
META_14 = ["Year", "Election", "Constituency (report no.)", "Assembly segment", "Polling station", "Row status",
           "Village (final)", "Village source", "PS building (final)", "Mandal (final)", "Mandal source"]
TAIL_14 = ["NOTA", "Total valid votes", "Rejected votes", "Total votes", "Total valid source"]


def df_2024():
    rows = [
        ["1 Ichchapuram", "1", "V1", "M1", "s", "src", "419", "367", None, "1", "792", "0", "21", "813", "1", "Form 20"],
        ["1 Ichchapuram", "2", "V2", "M1", "s", "src", "302", "135", None, "2", "446", "0", "17", "463", "1", "Form 20"],
        ["11 Kurupam (ST)", "5A", "V3", "M2", "s", "src", "100", "50", "10", None, "170", "2", "3", "175", "2", "Form 20"],
    ]
    return pd.DataFrame(rows, columns=META_19 + ["TDP", "YSRCP", "JSP", "INC"] + TAIL_19)


def df_2014():
    rows = [["2014", "Assembly", "120 Ichchapuram", "120 Ichchapuram", "1", "ok", "V1", "s", "b", "M1", "s",
             "271", None, "271", "209", "3", "539", "0", "542", "Form 20"]]
    return pd.DataFrame(rows, columns=META_14 + ["TDP", "BJP", "NDA (TDP+BJP)", "YSRCP"] + TAIL_14)


def test_parse_ac_offset_and_reservation():
    a = parse_ac(pd.Series(["120 Ichchapuram", "130 Kurupam (ST)"]), 2014)
    assert a["ac_no"].tolist() == [1, 11]
    assert a["reserved_from_name"].tolist()[1] == "ST"
    assert a["ac_name_clean"].tolist() == ["Ichchapuram", "Kurupam"]


def test_normalise_2024_totals_and_flags():
    res, long = normalise(df_2024(), 2024)
    assert res["booth_id"].tolist() == ["2024-001-1", "2024-001-2", "2024-011-5A"]
    assert res["ps_num"].tolist() == [1, 2, 5]
    # booth 1: 419+367+1 = 787 vs valid 792 -> gap 5 -> SMALL_DIFF; booth 2: 439 vs 446 -> GAP (7 votes, 1.6%)
    assert res["unallocated_votes"].tolist() == [5, 7, 10]
    assert res["qa_flag"].tolist() == ["SMALL_DIFF", "GAP", "GAP"]
    assert res["totals_consistent"].tolist() == [True, True, True]     # total = valid + rejected + NOTA
    assert set(long["party"]) == {"TDP", "YSRCP", "JSP", "INC"}
    assert (long["votes"] > 0).all() and long["votes"].sum() == res["party_votes_sum"].sum()


def test_normalise_2014_drops_nda_column_and_offsets():
    res, long = normalise(df_2014(), 2014)
    assert res["ac_no"].iloc[0] == 1 and res["booth_id"].iloc[0] == "2014-001-1"
    assert "NDA (TDP+BJP)" not in set(long["party"])           # no double counting
    assert res["party_votes_sum"].iloc[0] == 271 + 209
    assert res["nota_votes"].iloc[0] == 3


def test_duplicate_booth_raises():
    d = pd.concat([df_2024(), df_2024().iloc[[0]]])
    with pytest.raises(ValueError, match="duplicate"):
        normalise(d, 2024)


def test_ingest_end_to_end(tmp_path):
    pytest.importorskip("pyarrow")             # writes Parquet
    xlsx = tmp_path / "AP_2024_test.xlsx"
    official = pd.DataFrame({"AC": ["1", "1"], "Constituency": ["Ichchapuram"] * 2, "Role": ["Winner", "Runner-up"],
                             "Party": ["TDP", "YSRCP"], "Wikipedia": ["725", "505"], "Your file": ["", ""],
                             "Status": ["", ""]})
    with pd.ExcelWriter(xlsx) as w:
        pd.DataFrame({"Read me": ["test"]}).to_excel(w, sheet_name="Read me", index=False)
        df_2024().to_excel(w, sheet_name="Booth votes 2024 Assembly", index=False)
        official.to_excel(w, sheet_name="Check vs Wikipedia", index=False)
    assert detect_year(xlsx) == 2024

    data = tmp_path / "data"
    m = ingest([xlsx], data_dir=data)
    assert (data / "bronze" / "form20" / "AP_2024_Assembly_booths.xlsx").exists()
    qa = pd.read_parquet(data / "silver" / "booth_qa_by_ac.parquet")
    ac1 = qa[(qa.year == 2024) & (qa.ac_no == 1)].iloc[0]
    assert ac1["coverage_winner"] == pytest.approx(721 / 725) and ac1["status"] == "OK"
    assert len(qa[qa.year == 2024]) == 175                     # every AC listed, missing ones flagged
    assert (qa["status"] == "NO_BOOTH_DATA").sum() == 173
    assert m["summary"][2024]["booths"] == 3


def test_five_parties_plus_others_add_up():
    from delimitation.ingest_form20 import add_canonical_ac, consolidate_parties
    res, long = normalise(df_2024(), 2024)
    five = consolidate_parties(add_canonical_ac(res), long, ["TDP", "YSRCP", "JSP", "BJP", "INC"])
    parties = ["TDP", "YSRCP", "JSP", "BJP", "INC", "OTHER_PARTIES"]
    assert (five[parties].sum(axis=1) == five["valid_votes"]).all()
    assert five["OTHER_PARTIES"].tolist() == [5, 7, 10]             # unallocated votes folded into OTHER_PARTIES
    assert five["BJP"].eq(0).all()                           # missing party column -> 0, not an error
    assert five["match_status"].tolist() == ["MATCHED"] * 3  # valid + NOTA + rejected == total


def test_kept_parties_exceeding_valid_are_flagged_not_forced():
    from delimitation.ingest_form20 import add_canonical_ac, consolidate_parties
    d = df_2024()
    d.loc[0, "Total valid"] = "700"                          # parties already sum to 787
    res, long = normalise(d, 2024)
    five = consolidate_parties(add_canonical_ac(res), long, ["TDP", "YSRCP", "JSP", "BJP", "INC"])
    row = five.iloc[0]
    assert row["OTHER_PARTIES"] == 0 and row["match_status"] == "KEPT_PARTIES_EXCEED_VALID"
    assert row["TDP"] == 419                                 # party votes never altered
