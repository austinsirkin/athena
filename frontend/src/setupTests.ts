import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest runs without globals, so Testing Library can't register this itself.
afterEach(() => cleanup());

// jsdom has no layout; the app scrolls to the top on navigation.
window.scrollTo = () => {};
