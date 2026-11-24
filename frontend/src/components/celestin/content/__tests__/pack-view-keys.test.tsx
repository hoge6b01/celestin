// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { setLocale } from "@/paraglide/runtime";
import { PackView } from "../pack-view";

afterEach(() => {
  cleanup();
  setLocale("fr", { reload: false });
});

describe("pack key badges", () => {
  it.each([
    ["fr", "vérifiable", "solution à vérifier"],
    ["en", "checkable", "solution needs review"],
    ["nl", "controleerbaar", "oplossing nakijken"],
    ["de", "prüfbar", "Lösung prüfen"],
  ] as const)("renders statuses in %s", (locale, checkable, review) => {
    setLocale(locale, { reload: false });
    render(
      <PackView
        markdown={"#### 6.1.1 Test\n\n#### 6.1.2 Test\n\n#### 6.1.3 Test"}
        keys={[
          { ref: "6.1.1 a)", status: "material" },
          { ref: "6.1.2", status: "needs_review" },
          { ref: "6.1.3", status: "agrees" },
        ]}
      />,
    );
    const checked = screen.getAllByText(new RegExp(checkable));
    expect(checked).toHaveLength(2);
    expect(checked[0]?.getAttribute("lang")).toBe(locale);
    expect(screen.getByText(new RegExp(review))).toBeTruthy();
  });
});
