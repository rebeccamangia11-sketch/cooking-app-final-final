import json
from pathlib import Path
import streamlit as st
from collections import Counter

# -------------------------
# Paths and data loading
# -------------------------

BASE_DIR = Path(__file__).parent
RECIPES_FILE = BASE_DIR / "recipes.json"


def load_recipes():
    """Load recipes from the local JSON file."""
    if RECIPES_FILE.exists():
        try:
            with open(RECIPES_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError:
            # If the file is corrupted, show an error but do not crash completely
            st.error("Error reading recipes.json. Please check that the file is valid JSON.")
            return []
    return []


def save_recipes(recipes):
    """Save the list of recipes back to the JSON file."""
    with open(RECIPES_FILE, "w", encoding="utf-8") as f:
        json.dump(recipes, f, ensure_ascii=False, indent=2)


# -------------------------
# Helpers for ingredient normalization
# -------------------------

# Map user input forms to normalized ingredient tokens
NORMALIZATION_MAP = {
    # eggs / egg
    "egg": "egg",
    "eggs": "egg",

    # tomato / tomatoes
    "tomato": "tomato",
    "tomatoes": "tomato",

    # potatoes
    "potato": "potato",
    "potatoes": "potato",

    # berries
    "berry": "berries",
    "berries": "berries",

    # chickpeas
    "chickpea": "chickpeas",
    "chickpeas": "chickpeas",

    # lentils
    "lentil": "lentils",
    "lentils": "lentils",

    # noodles
    "noodle": "noodles",
    "noodles": "noodles",

    # peas
    "pea": "peas",
    "peas": "peas",

    # cheese family
    "cheese": "cheese",
    "parmesan": "cheese",
    "parmigiano": "cheese",
    "grana": "cheese",
    "pecorino": "cheese",
    "mozzarella": "cheese",
    "cheddar": "cheese",
}

# Aliases that expand generic user terms into real ingredients
ALIASES = {
    # All of these targets exist in recipes.json
    "pasta": ["pasta", "noodles", "couscous"],
    "fish": ["white fish", "salmon", "tuna", "shrimp"],
    "meat": ["chicken", "beef", "bacon", "turkey"],
    "cheese": ["cheese", "parmesan", "parmigiano", "mozzarella", "cheddar"],
}


def normalize_ingredient(word: str) -> str:
    """
    Normalize ingredients:
    - lowercase
    - strip spaces
    - map common plural/singular or variant forms to a canonical token
    """
    w = word.lower().strip()
    if not w:
        return w
    return NORMALIZATION_MAP.get(w, w)


def expand_and_normalize_tokens(raw_tokens):
    """
    - Clean each token (lower + strip via normalize_ingredient)
    - Apply NORMALIZATION_MAP
    - Expand ALIASES (e.g. 'pasta' -> ['pasta', 'noodles', 'couscous'])
    - Remove duplicates while preserving order
    """
    tokens = []
    for token in raw_tokens:
        w = token.strip()
        if not w:
            continue
        norm = normalize_ingredient(w)
        tokens.append(norm)
        if norm in ALIASES:
            tokens.extend(ALIASES[norm])

    # Deduplicate while preserving order
    seen = set()
    result = []
    for t in tokens:
        if t not in seen:
            seen.add(t)
            result.append(t)
    return result


def parse_ingredient_input(ingredients_input: str):
    """
    Robust parsing of user input:
    - if the user uses commas -> split on commas
    - if there are NO commas -> split on whitespace
    Then run everything through expand_and_normalize_tokens().
    """
    if not ingredients_input:
        return []

    if "," in ingredients_input:
        raw_parts = ingredients_input.split(",")
    else:
        # Case "tomato pasta cheese" without commas
        raw_parts = ingredients_input.split()

    return expand_and_normalize_tokens(raw_parts)


# -------------------------
# Recommendation logic
# -------------------------

def recommend_recipes(
    recipes,
    user_ingredients,
    max_time,
    difficulty,
    diet_filters,
    max_budget=None,
    tags_filter=None,
    avoid_ingredients=None,
):
    """
    Recommendation logic with:
    - HARD filters: diet, avoid_ingredients, (optionally) ingredient overlap
    - SOFT scoring: ingredient overlap, time, difficulty, budget, tags

    If user_ingredients is not empty, a recipe must share at least one of them.
    If diet_filters is not empty, a recipe must match those diets.
    If avoid_ingredients is not empty, a recipe must NOT contain them.
    """

    # Normalise inputs using the same logic everywhere
    user_ingredients = [
        normalize_ingredient(ing) for ing in (user_ingredients or []) if ing.strip()
    ]
    diet_filters = [d.lower().strip() for d in (diet_filters or [])]
    tags_filter = [t.lower().strip() for t in (tags_filter or [])]
    avoid_ingredients = [
        normalize_ingredient(a) for a in (avoid_ingredients or [])
    ]

    scored = []

    for recipe in recipes:
        # Normalise recipe ingredients too (lower + strip + NORMALIZATION_MAP)
        recipe_ings = [
            normalize_ingredient(ing) for ing in recipe["ingredients"]
        ]

        # -----------------------
        # HARD FILTERS
        # -----------------------

        # 1) Diet: if user specified a diet, recipe must be compatible
        if diet_filters:
            recipe_diet = [d.lower() for d in recipe.get("diet", [])]
            if not any(d in recipe_diet for d in diet_filters):
                continue

        # 2) Avoid ingredients (allergies / dislikes)
        if avoid_ingredients and any(a in recipe_ings for a in avoid_ingredients):
            continue

        # 3) Ingredient overlap as hard filter *only if* user entered something
        need_list = recipe_ings               # all ingredients in the recipe
        have_list = user_ingredients          # all ingredients user has
        have_set = set(have_list)

        common = [ing for ing in need_list if ing in have_set]
        missing = [ing for ing in need_list if ing not in have_set]

        if user_ingredients and not common:
            # User specified ingredients but this recipe doesn't use any of them
            continue

        # -----------------------
        # SOFT SCORING
        # -----------------------

        score = 0.0

        # Ingredient overlap (only meaningful if user_ingredients is not empty)
        if need_list:
            if user_ingredients:
                ingredient_score = len(common) / len(need_list)  # 0–1
            else:
                ingredient_score = 0.0
        else:
            ingredient_score = 0.0
        score += ingredient_score

        # Time: prefer recipes under the max_time, but do not exclude longer ones
        cook_time = recipe["cook_time"]
        if max_time and max_time > 0:
            if cook_time <= max_time:
                # Bonus: the faster, the better
                time_bonus = (max_time - cook_time) / max_time  # 0–1
                score += 0.3 * time_bonus
            else:
                # Penalty for being slower than requested, capped
                over_ratio = (cook_time - max_time) / max_time
                if over_ratio > 1:
                    over_ratio = 1
                score -= 0.3 * over_ratio

        # Difficulty: soft preference
        if difficulty != "Any":
            if recipe["difficulty"] == difficulty:
                score += 0.15
            else:
                score -= 0.05

        # Budget: soft preference if both budget and cost are provided
        cost = recipe.get("cost_per_person")
        if max_budget is not None and max_budget > 0 and cost is not None:
            if cost <= max_budget:
                score += 0.2
            else:
                over_ratio = (cost - max_budget) / max_budget
                if over_ratio > 1:
                    over_ratio = 1
                score -= 0.2 * over_ratio

        # Tags (cooking setup) as soft preference
        if tags_filter:
            recipe_tags = [t.lower() for t in recipe.get("tags", [])]
            if recipe_tags:
                matches = sum(1 for t in tags_filter if t in recipe_tags)
                if matches > 0:
                    match_ratio = matches / len(tags_filter)
                    score += 0.2 * match_ratio
                else:
                    score -= 0.05  # very small penalty

        scored.append((score, recipe, common, missing, ingredient_score))

    # -----------------------
    # FALLBACK IF NOTHING MATCHED INGREDIENTS
    # -----------------------

    if not scored:
        # No recipe passed the ingredient hard filter
        # -> relax ONLY the ingredient constraint but keep diet + avoid
        fallback = []
        for recipe in recipes:
            recipe_ings = [
                normalize_ingredient(ing) for ing in recipe["ingredients"]
            ]

            # Diet still hard
            if diet_filters:
                recipe_diet = [d.lower() for d in recipe.get("diet", [])]
                if not any(d in recipe_diet for d in diet_filters):
                    continue

            # Avoid ingredients still hard
            if avoid_ingredients and any(a in recipe_ings for a in avoid_ingredients):
                continue

            need_list = recipe_ings
            have_set = set(user_ingredients)
            common = [ing for ing in need_list if ing in have_set]
            missing = [ing for ing in need_list if ing not in have_set]

            cook_time = recipe["cook_time"]
            if max_time and max_time > 0:
                time_score = max(0.0, 1.0 - cook_time / max_time)
            else:
                time_score = 0.0

            # Same tuple structure as normal case
            fallback.append((time_score, recipe, common, missing, 0.0))

        # ALWAYS: best ingredient match first, then score
        fallback.sort(key=lambda x: (x[4], x[0]), reverse=True)
        return fallback[:3]

    # ALWAYS: best ingredient match first, then overall score
    scored.sort(key=lambda x: (x[4], x[0]), reverse=True)
    return scored


# -------------------------
# Streamlit App
# -------------------------

def main():
    st.title("Student Cooking Helper 🍳")

    # Load recipes
    recipes = load_recipes()
    if not recipes:
        st.error("No recipes available. Please check your recipes.json file.")
        return

    # Sidebar navigation
    st.sidebar.title("Navigation")
    page = st.sidebar.radio(
        "Go to:",
        ["Find a Recipe", "Add a New Recipe", "Weekly Planner", "About"]
    )

    # ------------------------------
    # PAGE 1: FIND A RECIPE
    # ------------------------------
    if page == "Find a Recipe":
        st.header("Find a Recipe Based on Your Ingredients 👩‍🍳👨‍🍳")
        st.caption("Tell us what you have in your kitchen and we’ll suggest what you can cook.")
        st.markdown(
            "_Tip: you don’t need to fill all filters. Start with ingredients and time, "
            "then add diet or allergies only if needed._"
        )

        col1, col2 = st.columns(2)

        # --- Left column: ingredients + difficulty ---
        with col1:
            ingredients_input = st.text_input(
                "Ingredients you have",
                placeholder="pasta, tomato, cheese, olive oil..."
            )
            # robust parsing + normalisation + aliases
            user_ingredients = parse_ingredient_input(ingredients_input)

            difficulty = st.selectbox(
                "Preferred difficulty",
                ["Any", "Easy", "Medium", "Hard"]
            )

        # --- Right column: time + budget + cooking setup ---
        with col2:
            max_time = st.slider(
                "Maximum cooking time (minutes)",
                5, 90, 20, 5
            )

            max_budget = st.number_input(
                "Maximum budget per person (€) (0 = no limit)",
                min_value=0.0,
                max_value=100.0,
                value=0.0,
                step=0.5
            )

            tags_filter = st.multiselect(
                "Cooking setup (optional)",
                ["one-pot", "microwave", "no-oven"],
                help="Useful if you only have a microwave, no oven, etc."
            )

        # --- Diet + avoid ingredients ---
        diet_filters = st.multiselect(
            "Diet preference (optional)",
            ["Vegetarian", "Vegan", "Omnivore", "Pescetarian"],
            help="Leave empty if you have no specific diet preference."
        )

        avoid_ingredients = st.multiselect(
            "Ingredients you want to avoid (allergies / dislikes)",
            ["peanut", "nuts", "milk", "egg", "shrimp", "fish", "gluten", "cheese"],
            help="This is a simple ingredient filter, not medical advice."
        )

        st.markdown("---")

        # --- Get suggestions ---
        if st.button("🍽️ Get recipe suggestions"):
            if not user_ingredients:
                st.warning("Please enter at least one ingredient.")
            else:
                budget_param = max_budget if max_budget > 0 else None

                results = recommend_recipes(
                    recipes,
                    user_ingredients,
                    max_time,
                    difficulty,
                    diet_filters,
                    max_budget=budget_param,
                    tags_filter=tags_filter,
                    avoid_ingredients=avoid_ingredients
                )

                # FEATURE 5: improved empty state
                if not results:
                    st.info(
                        "No recipes matched your search. Try:\n"
                        "- increasing the maximum time\n"
                        "- removing some diet or setup filters\n"
                        "- adding more ingredients\n"
                        "- or setting budget to 0 to ignore it"
                    )

                    quick = sorted(recipes, key=lambda r: r["cook_time"])[:3]
                    if quick:
                        st.markdown("### Quick suggestions anyway")
                        for r in quick:
                            st.write(f"- {r['name']} ({r['cook_time']} min)")
                else:
                    st.subheader("Recommended Recipes")

                    # Show up to 5 recipes – already sorted by best ingredient match
                    for i, (score, recipe, common, missing, ingredient_score) in enumerate(results[:5]):
                        recipe_name = recipe["name"]

                        with st.container():
                            # Highlight the very first result as Best Match
                            if i == 0:
                                st.markdown("🏆 **Best Match**")

                            st.markdown(f"### {recipe_name}")

                            diet_tags = ", ".join(recipe.get("diet", [])) or "Not specified"
                            cost = recipe.get("cost_per_person")
                            tags = recipe.get("tags", [])

                            info_line = (
                                f"⏱️ **Time:** {recipe['cook_time']} min | "
                                f"🎯 **Difficulty:** {recipe['difficulty']} | "
                                f"🌍 **Cuisine:** {recipe['cuisine']} | "
                                f"🥗 **Diet:** {diet_tags}"
                            )

                            extra_bits = []
                            if cost is not None:
                                extra_bits.append(f"💸 Cost/person: €{cost:.2f}")
                            if tags:
                                extra_bits.append(f"🍳 Setup: {', '.join(tags)}")

                            st.write(info_line)
                            if extra_bits:
                                st.write(" | ".join(extra_bits))

                            # Match %
                            match_percent = int(ingredient_score * 100)
                            st.write(f"🔍 Match with your ingredients: **{match_percent}%**")
                            st.progress(ingredient_score)

                            st.write(f"**Ingredients:** {', '.join(recipe['ingredients'])}")
                            st.write(f"**Matched ingredients:** {', '.join(common) if common else 'None'}")

                            if missing:
                                st.write(
                                    f"🛒 Ingredients you might need to buy: {', '.join(missing)}"
                                )

                            # FEATURE 3: "Why this recipe?" explanation
                            with st.expander("Why this recipe?"):
                                st.write(f"Ingredient match: {match_percent}%")
                                st.write(f"Time score: {'✓' if recipe['cook_time'] <= max_time else '✗'}")
                                if difficulty != "Any":
                                    st.write(
                                        "Difficulty preference match: "
                                        + ("✓" if recipe["difficulty"] == difficulty else "✗")
                                    )
                                if budget_param:
                                    if cost is None:
                                        st.write("Budget match: (no cost data for this recipe)")
                                    else:
                                        st.write(
                                            "Budget match: "
                                            + ("✓" if cost <= budget_param else "✗")
                                        )

                            with st.expander("Show instructions"):
                                st.write(recipe['instructions'])

                            st.markdown("---")

    # ------------------------------
    # PAGE 2: ADD A NEW RECIPE
    # ------------------------------
    elif page == "Add a New Recipe":
        st.header("Add a New Recipe 📝")
        st.caption("Help other students by sharing a simple, realistic recipe that works with limited time and budget.")

        # all fields are inside the form
        with st.form("recipe_form"):
            col1, col2 = st.columns(2)

            with col1:
                name = st.text_input("Recipe name")

                ingredients_str = st.text_input(
                    "Ingredients (comma-separated)",
                    placeholder="pasta, tomato, olive oil, salt..."
                )

                cook_time = st.number_input("Cook time (minutes)", 1, 240, 15)

            with col2:
                difficulty_new = st.selectbox("Difficulty", ["Easy", "Medium", "Hard"])

                cuisine = st.text_input(
                    "Cuisine (e.g. Chinese, Mediterranean)",
                    value="Global"
                )

                diet_options = ["vegetarian", "vegan", "omnivore", "pescetarian"]
                diet_selected = st.multiselect(
                    "Diet tags",
                    diet_options,
                    help="For example: vegetarian, vegan, omnivore..."
                )

                tags_options = ["one-pot", "microwave", "no-oven"]
                tags_selected = st.multiselect(
                    "Cooking setup tags (optional)",
                    tags_options,
                    help="For example: one-pot dishes or microwave-friendly recipes."
                )

                cost_per_person = st.number_input(
                    "Estimated cost per person (€)",
                    min_value=0.0,
                    max_value=100.0,
                    value=0.0,
                    step=0.5
                )

            instructions = st.text_area(
                "Instructions",
                placeholder="Write the main steps, in a simple and student-friendly way..."
            )

            submitted = st.form_submit_button("💾 Save Recipe")

            if submitted:
                if not name or not ingredients_str or not instructions:
                    st.error("Please fill in at least name, ingredients and instructions.")
                else:
                    new_recipe = {
                        "name": name,
                        "ingredients": [i.strip() for i in ingredients_str.split(",") if i.strip()],
                        "cook_time": int(cook_time),
                        "difficulty": difficulty_new,
                        "cuisine": cuisine or "Unknown",
                        "diet": diet_selected,
                        "cost_per_person": float(cost_per_person) if cost_per_person > 0 else None,
                        "tags": tags_selected,
                        "instructions": instructions
                    }
                    recipes.append(new_recipe)
                    save_recipes(recipes)

                    st.success(f"Recipe '{name}' has been saved successfully! 🎉")

    # ------------------------------
    # PAGE 3: WEEKLY PLANNER
    # ------------------------------
    elif page == "Weekly Planner":
        st.header("Weekly Meal Planner 📅")
        st.caption("Select one recipe per day and generate a simple shopping list.")

        if not recipes:
            st.warning("No recipes available. Please add some recipes first.")
        else:
            # Get all recipe names
            recipe_names = sorted({r["name"] for r in recipes})
            options = ["(None)"] + recipe_names

            days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

            st.subheader("Choose your recipes for each day")
            selections = {}
            for day in days:
                selections[day] = st.selectbox(
                    day,
                    options,
                    index=0,
                    key=f"planner_{day}"
                )

            if st.button("Generate weekly shopping list 🛒"):
                chosen_names = [name for name in selections.values() if name != "(None)"]

                if not chosen_names:
                    st.info("You did not select any recipes for this week.")
                else:
                    st.subheader("Your weekly plan")
                    for day in days:
                        name = selections[day]
                        if name != "(None)":
                            st.write(f"- **{day}**: {name}")

                    # Build ingredient list for all selected recipes
                    index_by_name = {r["name"]: r for r in recipes}
                    all_ingredients = []
                    for name in chosen_names:
                        recipe = index_by_name.get(name)
                        if recipe:
                            all_ingredients.extend(
                                ing.lower() for ing in recipe["ingredients"]
                            )

                    if all_ingredients:
                        counts = Counter(all_ingredients)
                        st.subheader("Shopping list (ingredients)")
                        st.caption(
                            "Since we do not store ingredient quantities, this list is only indicative."
                        )
                        for ing, count in sorted(counts.items()):
                            if count == 1:
                                st.write(f"- {ing}")
                            else:
                                st.write(f"- {ing} (used in {count} recipes)")
                    else:
                        st.info("No ingredients found for the selected recipes.")

    # ------------------------------
    # PAGE 4: ABOUT
    # ------------------------------
    elif page == "About":
        st.header("About the App 🍽️")

        st.markdown(
            """
This app was created as part of the *Programming* course at Nova School of Business and Economics.

We are a group of four students, all living away from home, and very familiar with the classic student struggle of opening the fridge and thinking:

*"I have food, but absolutely no idea what to cook."*

None of us is a professional chef (not even close), and creativity in the kitchen is not always our strongest skill.  
That’s why we decided to build something simple, helpful, and very student–oriented: an app that recommends easy recipes based on what you already have at home.

With this app, you can:

- type the ingredients you already have at home  
- choose how much time you want to spend cooking  
- set the difficulty level you are comfortable with  
- select your dietary preferences (vegetarian, vegan, pescetarian, omnivore)  
- optionally specify your cooking setup and ingredients you want to avoid

Our recommendation engine then suggests the most relevant recipes from a small, realistic, student–friendly recipe database.

If this app helps at least one “non-creative cook” avoid eating plain pasta with ketchup,  
we already consider it a success. 😄
            """
        )


if __name__ == "__main__":
    main()
