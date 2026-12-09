import Foundation

struct DigestStatus: Equatable, Sendable {
    var slot: String
    var ok: Bool
    var exitCode: Int
    var finishedAt: String
    var day: String
    var opportunities: String
    var bounties: String
    var digestsDir: String
    var hint: String

    var opportunityCount: Int { Self.parseCount(opportunities) }
    var bountyCount: Int { Self.parseCount(bounties) }

    /// Loud when the run failed or either digest kept anything worth opening.
    var isLoud: Bool { !ok || opportunityCount > 0 || bountyCount > 0 }

    private static func parseCount(_ raw: String) -> Int {
        Int(raw.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 0
    }

    static let empty = DigestStatus(
        slot: "—",
        ok: true,
        exitCode: 0,
        finishedAt: "waiting for first run",
        day: "—",
        opportunities: "?",
        bounties: "?",
        digestsDir: NSString(string: "~/Repositories/AsyncScout/digests").expandingTildeInPath,
        hint: "No status.json yet"
    )

    static func load(from url: URL) -> DigestStatus? {
        guard let data = try? Data(contentsOf: url),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return nil }

        let ok: Bool
        if let s = obj["status"] as? String {
            ok = s.uppercased() == "OK"
        } else if let code = obj["exit_code"] as? Int {
            ok = code == 0
        } else {
            ok = true
        }

        let exitCode = (obj["exit_code"] as? Int)
            ?? (obj["exit_code"] as? NSNumber)?.intValue
            ?? (ok ? 0 : 1)

        func str(_ key: String, fallback: String = "?") -> String {
            if let s = obj[key] as? String, !s.isEmpty { return s }
            if let n = obj[key] as? NSNumber { return n.stringValue }
            return fallback
        }

        let day = str("day", fallback: "—")
        let digestsDir = str(
            "digests_dir",
            fallback: NSString(string: "~/Repositories/AsyncScout/digests").expandingTildeInPath
        )
        let hint = str("hint", fallback: "digests/\(day)")

        return DigestStatus(
            slot: str("slot", fallback: "—"),
            ok: ok,
            exitCode: exitCode,
            finishedAt: str("finished_at", fallback: "—"),
            day: day,
            opportunities: str("opportunities"),
            bounties: str("bounties"),
            digestsDir: digestsDir,
            hint: hint
        )
    }
}
