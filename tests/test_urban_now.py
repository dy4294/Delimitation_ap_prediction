"""F22 urban / rural by today's urban local bodies, on SYNTHETIC LGD and census rows.

District 1, mandals 1001 (body "Bigtown", a 2011 town) and 1002 (new body "Newpet", no 2011 code); mandal 1003 has
no body; mandal 1004 is far away. Each test names the rule it checks (docs: src/delimitation/urban_now.py)."""
import pandas as pd

from delimitation.urban_now import _code, _key, apply_urban_basis, assign_units, body_tables


def lgd():
    ulb = pd.DataFrame([
        {"local_body_code": 1, "local_body_name": "Bigtown", "local_body_type_code": 4,
         "local_body_census_2011_code": "800001", "state_code": 28},
        {"local_body_code": 2, "local_body_name": "Newpet", "local_body_type_code": 7,
         "local_body_census_2011_code": "0", "state_code": 28},             # LGD writes 0 for 'no 2011 code'
        {"local_body_code": 3, "local_body_name": "Elsewhere", "local_body_type_code": 5,
         "local_body_census_2011_code": "800001", "state_code": 9}])        # another state: ignored
    wards = pd.DataFrame([
        {"local_body_code": 1, "subdistrict_code": "1001", "district_code": "11", "state_code": 28},
        {"local_body_code": 1, "subdistrict_code": "1001", "district_code": "11", "state_code": 28},
        {"local_body_code": 2, "subdistrict_code": "1002", "district_code": "11", "state_code": 28}])
    vil = pd.DataFrame([
        {"village_census_2011_code": c, "village_category": k, "district_code": "11", "state_code": 28}
        for c, k in [("100001", "Unmapped"), ("100002", "Rural"), ("100003", "Both"), ("100004", "Urban"),
                     ("100005", "Unmapped"), ("100006", "Unmapped"), ("100007", "Rural"), ("100008", "Rural"),
                     ("700001", "Unmapped"), ("700002", "Rural"), ("100009", "Rural")]])
    return ulb, wards, vil


def units():
    rows = [  # unit_id, census_code, type, name, 2011 R/U, people, LGD mandal, 2011 mandal
        ("u_town", "800001", "Town", "Bigtown (M + OG)", "Urban", 50000, 1001, "01001"),
        ("u_merged", "800002", "Town", "Oldtown (M)", "Urban", 20000, 1001, "01001"),          # statutory, merged
        ("u_ct_in", "700001", "Town", "Suburbia (CT)", "Urban", 9000, 1001, "01001"),          # CT, LGD Unmapped
        ("u_ct_out", "700002", "Town", "Farpur (CT)", "Urban", 8000, 1003, "01003"),           # CT, no body
        ("u_v_unm", "100001", "Village", "Absorbed", "Rural", 3000, 1001, "01001"),            # Unmapped, covered
        ("u_v_rur", "100002", "Village", "Quiet", "Rural", 2000, 1001, "01001"),               # Rural
        ("u_v_both", "100003", "Village", "Halfway", "Rural", 1500, 1001, "01001"),            # Both
        ("u_namesake", "100007", "Village", "Newpet", "Rural", 12000, 1002, "01002"),          # new body's namesake
        ("u_near", "100005", "Village", "Nearby", "Rural", 1000, 1003, "01003"),               # no body in mandal, 5 km
        ("u_far", "100006", "Village", "Faraway", "Rural", 900, 1004, "01004"),                # no body within 20 km
        ("u_split", "100004", "Village", "Newpart", "Rural", 800, 6833, "01001"),              # today's mandal 6833
    ]
    return pd.DataFrame(rows, columns=["unit_id", "census_code", "unit_type", "village_town_name", "rural_urban",
                                       "total_population", "lgd_mandal_code", "mandal_2011_code"])


XY = {"u_town": (80.0, 16.0), "u_merged": (80.02, 16.0), "u_ct_in": (80.01, 16.01), "u_ct_out": (80.6, 16.0),
      "u_v_unm": (80.03, 16.0), "u_v_rur": (80.05, 16.0), "u_v_both": (80.04, 16.0), "u_namesake": (80.2, 16.2),
      "u_near": (80.05, 16.04), "u_far": (81.0, 17.0), "u_split": (80.01, 15.99)}


def run(**kw):
    ulb, wards, vil = lgd()
    out = assign_units(units(), body_tables(ulb, wards), vil, XY, **kw)
    return out.set_index("unit_id")


def test_codes_and_names():
    assert _code("05027") == "5027" and _code(5027.0) == "5027" and _code("0") == "" and _code(None) == ""
    assert _key("Mandapeta (M + OG)") == _key("MANDAPETA") and _key("Vuyyuru") == _key("vuyyuru")


def test_body_table_ignores_other_states_and_reads_0_as_no_code():
    ulb, wards, _ = lgd()
    b = body_tables(ulb, wards).set_index("ulb_code")
    assert list(b.index) == ["1", "2"] and b.at["2", "census_code"] == "" and b.at["1", "subdistricts"] == {"1001"}


def test_rule1_a_2011_town_that_is_a_body():
    r = run()
    assert r.at["u_town", "urban_now"] and r.at["u_town", "ulb_name"] == "Bigtown"


def test_rule2_merged_statutory_town_joins_the_covering_body_and_a_ct_without_body_is_rural():
    r = run()
    assert r.at["u_merged", "ulb_name"] == "Bigtown" and "merged" in r.at["u_merged", "basis"]
    assert r.at["u_ct_in", "ulb_name"] == "Bigtown"                       # census town LGD lists as absorbed
    assert not r.at["u_ct_out", "urban_now"] and r.at["u_ct_out", "census_2011"] == "Urban"   # urban -> rural


def test_rule3_villages_lgd_lists_as_urban_and_the_new_body_namesake():
    r = run()
    assert r.at["u_v_unm", "ulb_name"] == "Bigtown" and not r.at["u_v_rur", "urban_now"]
    assert r.at["u_namesake", "ulb_name"] == "Newpet" and "new body" in r.at["u_namesake", "basis"]
    assert r.at["u_split", "ulb_name"] == "Bigtown"          # LGD mandal 6833 (split after 2011) -> its 2011 mandal
    assert r.at["u_near", "ulb_name"] == "Bigtown" and "km" in r.at["u_near", "basis"]
    assert not r.at["u_far", "urban_now"] and "rural" in r.at["u_far", "basis"]       # farther than max_km


def test_both_and_distance_are_settings():
    assert run().at["u_v_both", "urban_now"] and not run(both_counts_urban=False).at["u_v_both", "urban_now"]
    assert not run(max_km=1).at["u_near", "urban_now"]


def test_every_unit_once_and_people_kept():
    r = run()
    assert len(r) == len(units()) and r.index.is_unique
    assert r.loc[r["urban_now"], "ulb_name"].notna().all() and r.loc[~r["urban_now"], "ulb_name"].isna().all()


def test_apply_urban_basis_makes_one_town_per_body():
    un = run().reset_index()
    u = apply_urban_basis(units(), un).set_index("unit_id")
    assert u.at["u_town", "census_code"] == u.at["u_merged", "census_code"] == u.at["u_v_unm", "census_code"] == "ULB1"
    assert u.at["u_ct_out", "rural_urban"] == "Rural" and u.at["u_ct_out", "unit_type"] == "Village"
    assert u.at["u_namesake", "rural_urban"] == "Urban" and u.at["u_namesake", "unit_type"] == "Town"
    assert u.at["u_v_rur", "census_code"] == "100002"                     # rural places keep their own code


def test_config_override_for_a_merger_lgd_has_not_recorded():
    r = run(overrides={"100002": {"ulb": "1", "why": "merged 2012"}})
    assert r.at["u_v_rur", "ulb_name"] == "Bigtown" and "override" in r.at["u_v_rur", "basis"]
    import pytest
    with pytest.raises(ValueError, match="not in LGD"):
        run(overrides={"100002": {"ulb": "999"}})


def test_ct_without_body_rule_is_read():
    r = run(ct_without_body="urban")
    assert r.at["u_ct_out", "urban_now"] and "kept urban" in r.at["u_ct_out", "basis"]
    assert not run().at["u_ct_out", "urban_now"]
