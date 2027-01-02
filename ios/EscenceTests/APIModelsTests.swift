import XCTest
@testable import Escence

final class APIModelsTests: XCTestCase {
    func testDecodesRealMeInventoryDigestAndNativeAuthResponses() throws {
        let me = try TestFixtures.decode(CurrentContext.self, from: "me")
        XCTAssertEqual(me.userId, "00000000-0000-0000-0000-000000000001")
        XCTAssertEqual(me.householdId, "00000000-0000-0000-0000-000000000002")
        XCTAssertEqual(me.householdName, "Local household")
        XCTAssertEqual(me.role, "owner")
        XCTAssertEqual(me.timezone, "UTC")
        XCTAssertEqual(me.scanMode, "sync")

        let inventory = try TestFixtures.inventory()
        XCTAssertEqual(inventory.count, 7)
        let spinach = try XCTUnwrap(inventory.first { $0.name == "spinach" })
        XCTAssertEqual(spinach.status, .present)
        XCTAssertEqual(spinach.storageLocation, "fridge")
        XCTAssertEqual(spinach.expiresAt, LocalDate(year: 2027, month: 1, day: 1))
        XCTAssertEqual(spinach.expirySource, "estimate")
        XCTAssertEqual(spinach.quantityNote, "1")
        XCTAssertEqual(spinach.identified, true)
        XCTAssertFalse(spinach.isResolved)

        let yogurt = try XCTUnwrap(inventory.first { $0.name == "yogurt" })
        XCTAssertEqual(yogurt.pendingQuestion, "used_or_tossed")

        let leftovers = try XCTUnwrap(inventory.first { $0.name == "leftovers" })
        XCTAssertEqual(leftovers.status, .consumed)
        XCTAssertTrue(leftovers.isResolved)
        XCTAssertNil(leftovers.expiresAt)

        let digest = try TestFixtures.digest()
        XCTAssertEqual(digest.asOf, LocalDate(year: 2027, month: 1, day: 1))
        XCTAssertEqual(digest.horizonDays, 3)
        XCTAssertEqual(digest.autoResolved.map(\.name), ["leftovers"])
        XCTAssertEqual(digest.questions.map(\.name), ["yogurt"])
        XCTAssertEqual(digest.expiringSoon.map(\.name), ["yogurt", "cheese", "spinach", "apples"])

        let auth = try TestFixtures.decode(NativeAuthResponse.self, from: "native_auth")
        XCTAssertEqual(auth.token, "native-test-token")
        XCTAssertEqual(auth.tokenType, "bearer")
        XCTAssertEqual(auth.scanMode, "queue")
        XCTAssertEqual(auth.householdName, "Local household")
        XCTAssertEqual(auth.expiresInDays, 30)
        XCTAssertEqual(auth.context.userId, me.userId)
        XCTAssertEqual(auth.context.householdId, me.householdId)
    }

    func testDecodesScanShoppingAndLocationResponses() throws {
        let locations = try TestFixtures.decode([LocationOption].self, from: "locations")
        XCTAssertEqual(locations.map(\.name), ["fridge", "freezer", "pantry", "counter", "garage_freezer"])
        XCTAssertEqual(locations.last?.kind, "freezer")

        let shopping = try TestFixtures.decode([ShoppingListItem].self, from: "shopping")
        XCTAssertEqual(shopping.map(\.id), ["shop-milk", "shop-spinach", "shop-eggs"])
        XCTAssertEqual(shopping.first?.lastOutcome, "used")
        XCTAssertEqual(shopping.last?.lastOutcome, "low")
        XCTAssertEqual(
            shopping.first?.createdAt,
            APIDateParser.date(from: "2027-01-01T12:00:00Z")
        )

        let upload = try TestFixtures.decode(ScanUploadResponse.self, from: "scan_upload")
        XCTAssertEqual(upload.scanId, "scan-123")
        XCTAssertEqual(upload.status, .awaitingUpload)
        XCTAssertEqual(upload.uploadMethod, "PUT")
        XCTAssertEqual(upload.uploadHeaders["Content-Type"], "video/mp4")
        XCTAssertEqual(upload.expiresInSeconds, 900)

        let processing = try TestFixtures.decode(ScanDetail.self, from: "scan_detail_processing")
        XCTAssertEqual(processing.status, .processing)
        XCTAssertTrue(processing.observations.isEmpty)

        let completed = try TestFixtures.decode(ScanDetail.self, from: "scan_detail_completed")
        XCTAssertEqual(completed.status, .completed)
        XCTAssertEqual(completed.observations.map(\.name), ["spinach", "milk", "unidentified jar"])
        XCTAssertEqual(completed.observations.first?.brand, "Earthbound")
        XCTAssertEqual(completed.observations.first?.confidence, 0.92)
        XCTAssertEqual(completed.observations.last?.isIdentified, false)
        XCTAssertEqual(completed.warnings, ["Audio was quiet in this clip."])
        XCTAssertEqual(completed.transcript, "This is the top shelf and the door.")

        let failed = try TestFixtures.decode(ScanDetail.self, from: "scan_detail_failed")
        XCTAssertEqual(failed.status, .failed)
        XCTAssertEqual(failed.errorCode, "scan_failed")

        let sync = try TestFixtures.decode(SyncScanResponse.self, from: "scan_sync")
        XCTAssertEqual(sync.scanId, "scan-sync-1")
        XCTAssertEqual(sync.provider, "gemini")
        XCTAssertEqual(sync.items.first?.name, "spinach")
        XCTAssertEqual(sync.observations.count, 3)
    }

    func testDecodesMealPreferencesAndIdeas() throws {
        let preferences = try TestFixtures.decode(MealPreferences.self, from: "meal_preferences")
        XCTAssertEqual(preferences.diet, "vegetarian")
        XCTAssertEqual(preferences.cuisines, ["indian"])
        XCTAssertEqual(preferences.mealTypes, ["breakfast", "lunch", "dinner"])
        XCTAssertEqual(preferences.avoidIngredients, ["peanuts"])
        XCTAssertEqual(preferences.maxPrepMinutes, 30)

        let ideas = try TestFixtures.decode([MealIdea].self, from: "meal_ideas")
        XCTAssertEqual(ideas.map(\.recipeId), ["masala-scrambled-eggs", "masala-oats"])
        let first = ideas[0]
        XCTAssertEqual(first.title, "Masala scrambled eggs")
        XCTAssertEqual(first.mealTypes, ["breakfast", "lunch"])
        XCTAssertEqual(first.uses.map(\.ingredient), ["Eggs", "Onion", "Tomato"])
        XCTAssertEqual(first.uses.first?.daysUntilExpiry, 0)
        XCTAssertEqual(first.missingIngredients, ["Cilantro"])
        XCTAssertEqual(first.steps.count, 2)
        XCTAssertEqual(ideas[1].missingIngredients, ["Carrot", "Peas"])
    }

    func testAPIDateParserHandlesFractionalAndWholeSeconds() {
        XCTAssertNotNil(APIDateParser.date(from: "2027-01-01T12:00:00Z"))
        XCTAssertNotNil(APIDateParser.date(from: "2027-01-01T12:00:00.123456+00:00"))
        XCTAssertNil(APIDateParser.date(from: "2027-01-01"))
    }

    func testLocalDateRejectsImpossibleDates() {
        XCTAssertNil(LocalDate(isoString: "2027-02-30"))
        XCTAssertNil(LocalDate(isoString: "2027-13-01"))
        XCTAssertNil(LocalDate(isoString: "not-a-date"))
        XCTAssertNotNil(LocalDate(isoString: "2028-02-29"))
        XCTAssertNil(LocalDate(isoString: "2027-02-29"))
    }

    func testLocalDateUsesCalendarDaysNotUTCMidnight() throws {
        let calendar = TestFixtures.calendar
        let expiry = try XCTUnwrap(LocalDate(isoString: "2027-01-01"))
        // 2027-01-01 07:30 UTC is still 2026-12-31 in Los Angeles.
        var losAngeles = Calendar(identifier: .gregorian)
        losAngeles.timeZone = try XCTUnwrap(TimeZone(identifier: "America/Los_Angeles"))
        let now = try XCTUnwrap(calendar.date(from: DateComponents(
            year: 2027, month: 1, day: 1, hour: 7, minute: 30
        )))
        XCTAssertEqual(expiry.daysUntil(from: now, calendar: losAngeles), 1)
        XCTAssertEqual(expiry.daysUntil(from: TestFixtures.now, calendar: calendar), 0)
    }

    func testGoogleSignInRequestEncodesSnakeCaseFields() throws {
        let request = GoogleSignInRequest(
            idToken: "id-token",
            nonce: "nonce-value",
            inviteToken: "invite-value",
            termsAccepted: true
        )
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        let object = try XCTUnwrap(
            JSONSerialization.jsonObject(with: encoder.encode(request)) as? [String: Any]
        )
        XCTAssertEqual(object["id_token"] as? String, "id-token")
        XCTAssertEqual(object["nonce"] as? String, "nonce-value")
        XCTAssertEqual(object["invite_token"] as? String, "invite-value")
        XCTAssertEqual(object["terms_accepted"] as? Bool, true)
    }
}
