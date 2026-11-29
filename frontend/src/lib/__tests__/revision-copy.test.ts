// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { m } from "@/paraglide/messages";
import { withLocale } from "@/test/locale";

describe("revision Bilan introduction", () => {
  it.each([
    ["fr", "Exercices vérifiés"],
    ["en", "Checked exercises"],
    ["nl", "Nagekeken oefeningen"],
    ["de", "Geprüfte Aufgaben"],
  ] as const)(
    "names the checked group without implementation detail in %s",
    async (language, group) => {
      await withLocale(language, () => {
        expect(m.revision_bilan_lead()).toContain(group);
        expect(m.revision_bilan_lead()).not.toMatch(/\bcode\b/i);
        if (language === "de") {
          expect(m.revision_bilan_lead()).toBe(
            "Deine Einschätzungen hast du nach jeder Frage selbst gegeben. Bei „Geprüfte Aufgaben“ steht, was die automatische Prüfung ergeben hat.",
          );
        }
      });
    },
  );
  it.each([
    ["fr", "« x + 1 »"],
    ["en", "“x + 1”"],
    ["nl", "“x + 1”"],
    ["de", "„x + 1“"],
  ] as const)("uses interface-language quotation in %s", async (language, expected) => {
    await withLocale(language, () =>
      expect(m.revision_variant_quoted({ text: "x + 1" })).toBe(expected),
    );
  });
});
