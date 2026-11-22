"""
Tests for the pure logic behind diary writes.

Serving planning needs no network access or MyFitnessPal credentials, so
these run anywhere.
"""

import pytest

from mfp_mcp import server


@pytest.fixture
def food():
    """A food with several serving sizes, shaped like the v2 API returns them."""
    return {
        "id": "167417344692029",
        "version": "198470069641213",
        "description": "Grilled Chicken Breast",
        "serving_sizes": [
            {
                "id": "65976937717733",
                "value": 4.0,
                "unit": "oz",
                "nutrition_multiplier": 1.13,
                "gram_weight": 113.0,
                "index": 0,
            },
            {
                "id": "65979076779877",
                "value": 1.0,
                "unit": "medium breast",
                "nutrition_multiplier": 1.2,
                "gram_weight": 120.0,
                "index": 1,
            },
            {
                "id": "66528832593765",
                "value": 1.0,
                "unit": "cup, cooked, diced",
                "nutrition_multiplier": 1.35,
                "gram_weight": 135.0,
                "index": 2,
            },
        ],
    }


@pytest.fixture
def cottage_cheese():
    """Weight and volume servings of one food - its data gives the density."""
    return {
        "id": "102973463954597",
        "description": "Cottage Cheese, Fat Free",
        "serving_sizes": [
            {"value": 1.0, "unit": "cup", "nutrition_multiplier": 2.26},
            {"value": 100.0, "unit": "g", "nutrition_multiplier": 1.0},
            {"value": 1.0, "unit": "g", "nutrition_multiplier": 0.01},
        ],
    }


@pytest.fixture
def apple():
    return {
        "id": "31627767967333",
        "description": "Apple",
        "serving_sizes": [
            {"value": 1.0, "unit": 'medium (3" dia) (182g)', "nutrition_multiplier": 1.82},
            {"value": 1.0, "unit": "gram(s)", "nutrition_multiplier": 0.01},
        ],
    }


class TestPlanServingMatching:
    def test_defaults_to_first_serving_when_no_unit_given(self, food):
        serving, servings = server.plan_serving(food, 2)
        assert serving["unit"] == "oz"
        assert servings == 2

    def test_matches_unit_exactly(self, food):
        assert server.plan_serving(food, 1, "medium breast")[0]["unit"] == "medium breast"

    def test_matching_is_case_insensitive(self, food):
        assert server.plan_serving(food, 1, "MEDIUM BREAST")[0]["unit"] == "medium breast"

    def test_matching_ignores_surrounding_whitespace(self, food):
        assert server.plan_serving(food, 1, "  oz  ")[0]["unit"] == "oz"

    def test_matches_on_the_head_of_a_serving_label(self, food):
        # "cup" should find "cup, cooked, diced"
        assert server.plan_serving(food, 1, "cup")[0]["unit"] == "cup, cooked, diced"

    def test_unit_spellings_are_aliases(self, apple):
        for spelling in ("g", "grams", "gram", "gm", "GRAMOS"):
            serving, servings = server.plan_serving(apple, 100, spelling)
            assert serving["unit"] == "gram(s)", spelling
            assert servings == 100

    def test_a_gram_request_does_not_match_grams_inside_another_label(self):
        # "g" must not hit the "(182g)" in "medium (182g)" - that is how
        # "100 g of apple" once became 100 apples.
        food = {
            "id": "1",
            "serving_sizes": [
                {"value": 1.0, "unit": "medium (182g)", "nutrition_multiplier": 1.82},
            ],
        }
        with pytest.raises(RuntimeError, match="Available units"):
            server.plan_serving(food, 100, "g")

    def test_unknown_unit_raises_with_the_valid_units(self, food):
        # A silent fallback to the default serving logged confidently wrong
        # food (100 g of apple -> 100 apples); refusing lets the caller fix it.
        with pytest.raises(RuntimeError, match="Available units: 'oz'"):
            server.plan_serving(food, 1, "furlong")

    def test_returns_only_fields_the_diary_api_permits(self, food):
        # MFP rejects the whole request if id/gram_weight/index are included.
        assert set(server.plan_serving(food, 1)[0]) == {
            "value",
            "unit",
            "nutrition_multiplier",
        }

    def test_carries_through_the_nutrition_multiplier(self, food):
        assert server.plan_serving(food, 1, "medium breast")[0]["nutrition_multiplier"] == 1.2

    def test_raises_when_food_has_no_serving_sizes(self):
        with pytest.raises(RuntimeError, match="no serving sizes"):
            server.plan_serving({"id": "123", "serving_sizes": []}, 1)

    def test_raises_when_serving_sizes_key_is_absent(self):
        with pytest.raises(RuntimeError, match="no serving sizes"):
            server.plan_serving({"id": "123"}, 1)


class TestPlanServingConversion:
    def test_converts_to_the_users_usual_unit(self, cottage_cheese):
        # 0.9 cup of a food whose cup is 2.26x base and gram is 0.01x base
        serving, servings = server.plan_serving(cottage_cheese, 0.9, "cup", "g")
        assert serving["unit"] == "g"
        assert servings == pytest.approx(203.4)

    def test_conversion_preserves_nutrition(self, cottage_cheese):
        serving, servings = server.plan_serving(cottage_cheese, 0.9, "cup", "g")
        assert servings * serving["nutrition_multiplier"] / serving["value"] == pytest.approx(
            0.9 * 2.26
        )

    def test_default_serving_is_converted_to_the_usual_unit(self, apple):
        # "one apple" with no unit, for a user who logs apples in grams
        serving, servings = server.plan_serving(apple, 1, None, "gram(s)")
        assert serving["unit"] == "gram(s)"
        assert servings == pytest.approx(182)

    def test_fixed_weight_conversion_when_food_lacks_the_unit(self, apple):
        serving, servings = server.plan_serving(apple, 2, "oz")
        assert serving["unit"] == "gram(s)"
        assert servings == pytest.approx(56.7, abs=0.01)

    def test_pounds_to_grams(self, cottage_cheese):
        serving, servings = server.plan_serving(cottage_cheese, 1, "lb", "g")
        assert servings == pytest.approx(453.59, abs=0.01)

    def test_weight_never_crosses_to_volume_by_a_fixed_factor(self):
        # Without the food's own density there is no honest g -> ml.
        drink = {
            "id": "2",
            "serving_sizes": [{"value": 1.0, "unit": "ml", "nutrition_multiplier": 0.01}],
        }
        with pytest.raises(RuntimeError, match="Available units"):
            server.plan_serving(drink, 100, "g")

    def test_pattern_unit_the_food_lacks_is_ignored(self, food):
        serving, servings = server.plan_serving(food, 1, "medium breast", "g")
        assert serving["unit"] == "medium breast"
        assert servings == 1

    def test_no_pattern_logs_in_the_requested_unit(self, cottage_cheese):
        serving, servings = server.plan_serving(cottage_cheese, 0.5, "cup")
        assert serving["unit"] == "cup"
        assert servings == 0.5


class TestPlanServingMultiUnitServings:
    """MFP's `servings` counts servings of the chosen serving, each `value`
    units - not an amount. These are the real Scotsburn cottage cheese
    servings, where every serving has value != 1 or a duplicate label."""

    @pytest.fixture
    def scotsburn(self):
        return {
            "id": "102973463954597",
            "serving_sizes": [
                {"value": 0.5, "unit": "cup", "nutrition_multiplier": 1.0},
                {"value": 1.0, "unit": "cup", "nutrition_multiplier": 2.0},
                {"value": 125.0, "unit": "g", "nutrition_multiplier": 1.0},
                {"value": 1.0, "unit": "g", "nutrition_multiplier": 0.008},
            ],
        }

    def test_cups_to_grams_preserves_nutrition(self, scotsburn):
        # 0.9 cup is 1.8x base (100 cal base -> 180 cal); in grams that is 225 g
        serving, servings = server.plan_serving(scotsburn, 0.9, "cup", "g")
        assert serving["unit"] == "g"
        assert servings * serving["nutrition_multiplier"] == pytest.approx(1.8)
        assert servings * serving["value"] == pytest.approx(225)

    def test_target_serving_with_value_other_than_one(self):
        # Only a "125 g" serving exists: 250 g must be 2 servings of it, not 250.
        food = {
            "id": "3",
            "serving_sizes": [
                {"value": 1.0, "unit": "cup", "nutrition_multiplier": 2.0},
                {"value": 125.0, "unit": "g", "nutrition_multiplier": 1.0},
            ],
        }
        serving, servings = server.plan_serving(food, 1, "cup", "g")
        assert serving["value"] == 125.0
        assert servings == pytest.approx(2)

    def test_omitted_unit_counts_servings_of_a_multi_unit_default(self, food):
        # The default serving is "4 oz"; quantity 2 means two of those = 8 oz.
        serving, servings = server.plan_serving(food, 2)
        assert servings * serving["nutrition_multiplier"] == pytest.approx(2 * 1.13)


class TestPlanServingGramAmbiguity:
    """Regression test: a food listing both a "100 g" pack (value=100) and a
    per-gram entry (value=1) under the same unit must pick the value=1 one,
    or unit="g", quantity=10 silently logs 1000g instead of 10g."""

    @pytest.fixture
    def food_with_ambiguous_gram_units(self):
        return {
            "id": "195598859879997",
            "version": "195598859879997",
            "description": "Lidl chicken slice",
            "serving_sizes": [
                {
                    "id": "32177514293237",
                    "value": 100.0,
                    "unit": "g",
                    "nutrition_multiplier": 1.0,
                    "gram_weight": 1.0,
                    "index": 0,
                },
                {
                    "id": "32727270107125",
                    "value": 1.0,
                    "unit": "g",
                    "nutrition_multiplier": 0.01,
                    "gram_weight": 0.01,
                    "index": 1,
                },
            ],
        }

    def test_prefers_the_per_unit_gram_entry_over_the_bundled_pack(
        self, food_with_ambiguous_gram_units
    ):
        serving, servings = server.plan_serving(food_with_ambiguous_gram_units, 10, "g")
        assert serving["value"] == 1.0
        assert serving["nutrition_multiplier"] == 0.01
        assert servings == 10


class TestMislabeledServing:
    """Regression: MFP's Apple lists a "100 g" serving that really holds a
    182 g medium apple's nutrition. Matching its label turned 100 g into
    182 g. Its per-gram nutrition disagrees with every other weight unit."""

    @pytest.fixture
    def apple(self):
        return {
            "id": "133467915355493",
            "version": "123572290723301",
            "description": "Apple",
            "serving_sizes": [
                {"value": 1.0, "unit": 'medium (3" dia)', "nutrition_multiplier": 1.0, "gram_weight": 182.0},
                {"value": 1.0, "unit": "oz", "nutrition_multiplier": 0.15576923, "gram_weight": 28.35},
                {"value": 1.0, "unit": "gram(s)", "nutrition_multiplier": 0.0054945056, "gram_weight": 1.0},
                {"value": 1.0, "unit": "lb(s)", "nutrition_multiplier": 2.4923077, "gram_weight": 453.6},
                {"value": 1.0, "unit": "kg(s)", "nutrition_multiplier": 5.4946156, "gram_weight": 1000.02},
                {"value": 100.0, "unit": "g", "nutrition_multiplier": 1.0, "gram_weight": 182.0},
            ],
        }

    def test_100_g_logs_100_g(self, apple):
        serving, servings = server.plan_serving(apple, 100, "g", "gram(s)")
        assert serving["unit"] == "gram(s)"
        assert servings == pytest.approx(100, rel=1e-3)

    def test_100_g_without_pattern_unit(self, apple):
        serving, servings = server.plan_serving(apple, 100, "g")
        assert servings * serving["nutrition_multiplier"] == pytest.approx(0.5495, rel=1e-3)
