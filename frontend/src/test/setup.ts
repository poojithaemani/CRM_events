import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Testing Library only unmounts automatically when test globals are enabled; this project imports them explicitly.
afterEach(cleanup);

// jsdom does no layout, so it has no scrollIntoView; a no-op lets components call it (tests can spy on it).
Element.prototype.scrollIntoView = function scrollIntoView() {};
