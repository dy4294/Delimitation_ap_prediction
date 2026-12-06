# SAMPLE data — synthetic, NOT real districts

`sample_district_population.csv` holds made-up district populations (28-district and 13-district
versions) that add up to AP's 2011 total, so seat quotas look realistic. Names are "SAMPLE District NN".

Used only for testing the pipeline (`--sample`). Every run made from it is marked `data_kind: SAMPLE`
in its manifest and must be shown as SAMPLE on the dashboard. Real district data arrives in task T1.3
as `data/silver/district_population.parquet`.
