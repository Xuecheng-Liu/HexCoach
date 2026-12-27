import { describe, expect, it } from "vitest";
import { formatUsd, pct, signedPct } from "../lib/format";
import { getRarityLabel, getSlotShortName, I18N, t } from "../lib/i18n";

describe("i18n parity and formatting", () => {
  it("keeps identical key sets across zh and en dictionaries", () => {
    const zhKeys = Object.keys(I18N.zh).sort();
    const enKeys = Object.keys(I18N.en).sort();
    expect(enKeys).toEqual(zhKeys);
  });

  it("interpolates variables cleanly", () => {
    expect(t("zh", "top_pct_fmt", { p: 5, g: "1,234" })).toBe("前 5% · 1,234 局");
    expect(t("en", "top_pct_fmt", { p: 5, g: "1,234" })).toBe("Top 5% · 1,234 games");
    expect(getRarityLabel("en", "prismatic")).toBe("Prismatic");
    expect(getSlotShortName("zh", 0)).toBe("左槽");
  });

  it("formats percentages and USD safely", () => {
    expect(pct(0.5432)).toBe("54.3%");
    expect(signedPct(0.025)).toBe("+2.5%");
    expect(signedPct(-0.012)).toBe("-1.2%");
    expect(formatUsd(0.00234)).toBe("0.0023");
    expect(formatUsd(1.2345)).toBe("1.234");
  });
});
