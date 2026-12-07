import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import App from "./App";
import * as api from "./api/meta";

describe("App", () => {
  it("shows the API version when the backend answers", async () => {
    vi.spyOn(api, "fetchMeta").mockResolvedValue({
      ok: true,
      value: { name: "Athena", version: "9.9.9" },
    });
    render(<App />);
    expect(screen.getByRole("heading", { name: "Athena" })).toBeInTheDocument();
    expect(await screen.findByText("API version 9.9.9")).toBeInTheDocument();
  });

  it("degrades gracefully when the backend is down", async () => {
    vi.spyOn(api, "fetchMeta").mockResolvedValue({ ok: false, error: "HTTP 503" });
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("API unavailable (HTTP 503)");
  });
});
