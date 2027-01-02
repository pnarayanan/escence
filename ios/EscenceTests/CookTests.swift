import XCTest
@testable import Escence

private final class FakeMealAPI: MealAPI {
    var preferencesResult: Result<MealPreferences, Error> = .success(.defaults)
    var updateResult: Result<MealPreferences, Error> = .success(.defaults)
    var ideasResult: Result<[MealIdea], Error> = .success([])
    var addMissingResult: Result<[ShoppingListItem], Error> = .success([])

    private(set) var mealQueries: [(meal: String?, limit: Int)] = []
    private(set) var updateCalls: [MealPreferences] = []
    private(set) var addMissingCalls: [String] = []

    func mealPreferences(token: String) async throws -> MealPreferences {
        try preferencesResult.get()
    }

    func updateMealPreferences(
        token: String,
        preferences: MealPreferences
    ) async throws -> MealPreferences {
        updateCalls.append(preferences)
        return try updateResult.get()
    }

    func mealIdeas(token: String, meal: String?, limit: Int) async throws -> [MealIdea] {
        mealQueries.append((meal, limit))
        return try ideasResult.get()
    }

    func addMissingRecipeIngredients(
        token: String,
        recipeID: String
    ) async throws -> [ShoppingListItem] {
        addMissingCalls.append(recipeID)
        return try addMissingResult.get()
    }
}

@MainActor
final class CookTests: XCTestCase {
    private func fixtures() throws -> (MealPreferences, [MealIdea]) {
        (
            try TestFixtures.decode(MealPreferences.self, from: "meal_preferences"),
            try TestFixtures.decode([MealIdea].self, from: "meal_ideas")
        )
    }

    func testCookFormattingUsesReadableSummaries() throws {
        let (preferences, ideas) = try fixtures()
        XCTAssertEqual(
            CookFormat.preferencesSummary(preferences),
            "Vegetarian · Indian · Breakfast, Lunch, Dinner · up to 30 min · avoiding peanuts"
        )
        XCTAssertEqual(CookFormat.expiryLabel(nil), "")
        XCTAssertEqual(CookFormat.expiryLabel(0), "use today")
        XCTAssertEqual(CookFormat.expiryLabel(1), "use soon")
        XCTAssertEqual(CookFormat.expiryLabel(3), "in 3 days")
        XCTAssertEqual(
            CookFormat.usesSummary(ideas[0]),
            "Eggs (use today), Onion (in 4 days), Tomato (in 2 days)"
        )
        XCTAssertEqual(CookFormat.missingSummary(ideas[0]), "Cilantro")
        XCTAssertEqual(CookFormat.missingSummary(ideas[1]), "Carrot, Peas")
        XCTAssertEqual(CookFormat.ideaMeta(ideas[0]), "10 min · Indian · High protein")
        XCTAssertEqual(CookFormat.ideaMeta(ideas[1]), "15 min · Indian · Light · Vegan")
    }

    func testViewModelLoadsFiltersSavesAndAddsMissingIngredients() async throws {
        let (preferences, ideas) = try fixtures()
        let shopping = try TestFixtures.decode([ShoppingListItem].self, from: "shopping")
        let api = FakeMealAPI()
        api.preferencesResult = .success(preferences)
        api.ideasResult = .success(ideas)
        api.updateResult = .success(preferences)
        api.addMissingResult = .success(shopping)
        let model = CookViewModel(api: api, token: "bearer-token", onUnauthorized: {})

        await model.loadIfNeeded()
        XCTAssertTrue(model.hasLoaded)
        XCTAssertEqual(model.preferences, preferences)
        XCTAssertEqual(model.ideas.map(\.recipeId), ["masala-scrambled-eggs", "masala-oats"])
        XCTAssertEqual(api.mealQueries.first?.meal, nil)
        XCTAssertEqual(api.mealQueries.first?.limit, 3)

        await model.selectMealFilter("breakfast")
        XCTAssertEqual(model.mealFilter, "breakfast")
        XCTAssertEqual(api.mealQueries.last?.meal, "breakfast")

        let updated = MealPreferences(
            diet: "vegan",
            cuisines: ["indian"],
            mealTypes: ["dinner"],
            avoidIngredients: ["dairy"],
            maxPrepMinutes: 30
        )
        api.updateResult = .success(updated)
        let saveError = await model.savePreferences(updated)
        XCTAssertNil(saveError)
        XCTAssertEqual(api.updateCalls.last, updated)
        XCTAssertEqual(model.preferences, updated)
        XCTAssertEqual(api.mealQueries.last?.meal, "breakfast")
        XCTAssertTrue(model.isLoading == false)

        await model.addMissing(for: ideas[0])
        XCTAssertEqual(api.addMissingCalls, ["masala-scrambled-eggs"])
        XCTAssertTrue(model.isAdded(ideas[0]))
        XCTAssertFalse(model.isAdding(ideas[0]))
    }

    func testViewModelSurfacesActionAndSaveErrors() async throws {
        let (preferences, ideas) = try fixtures()
        let api = FakeMealAPI()
        api.preferencesResult = .success(preferences)
        api.ideasResult = .success(ideas)
        let model = CookViewModel(api: api, token: "bearer-token", onUnauthorized: {})
        await model.loadIfNeeded()

        api.addMissingResult = .failure(APIError.network())
        await model.addMissing(for: ideas[0])
        XCTAssertEqual(model.actionError, APIError.network().message)
        XCTAssertFalse(model.isAdded(ideas[0]))

        api.updateResult = .failure(APIError.network())
        let error = await model.savePreferences(preferences)
        XCTAssertEqual(error, APIError.network().message)
        model.clearActionError()
        XCTAssertNil(model.actionError)
    }
}
