import { expect, test } from "bun:test";
import {
  createRootRoute,
  createRoute,
  createRouter,
  createMemoryHistory,
} from "@tanstack/react-router";

test("Router returns the match tuple required by the installed Start SSR handler", () => {
  const root = createRootRoute();
  const index = createRoute({ getParentRoute: () => root, path: "/" });
  const router = createRouter({
    routeTree: root.addChildren([index]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  });
  const result = router.getMatchedRoutes("/");
  expect(Array.isArray(result)).toBe(true);
  const [matchedRoutes, rawParams, foundRoute] = result;
  expect(matchedRoutes.length).toBe(2);
  expect(rawParams).toEqual({});
  expect(foundRoute?.id).toBe("/");
});
