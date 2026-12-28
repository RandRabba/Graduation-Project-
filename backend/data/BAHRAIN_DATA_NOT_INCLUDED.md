# Bahrain Food Composition Table: not included

`bahrain_food_database.json` (the Bahrain Food Composition Table) is **not committed**. It may not be
distributed until the Ministry of Health gives written permission.

## Effect on the tests

Without the file, the Bahrain nutrition tests and the meal-analysis tests that load it fail with
`BahrainDatasetError` / `FileNotFoundError`. With the licensed file in this folder, the full backend suite
passes: **1,190 passed, 10 skipped**.

## Setup

Place the licensed file at `backend/data/bahrain_food_database.json` locally. Never commit it.
