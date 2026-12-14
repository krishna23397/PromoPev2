import { lazy, Suspense, useEffect } from "react";
import { navigate, usePathname } from "@/lib/router";
import { useSession } from "@/lib/session";
import LoginPage from "@/pages/Login";
import OnboardingPage from "@/pages/Onboarding";
import StudioPage from "@/pages/Studio";
import { useUseCase } from "@/lib/spec";

/** The reference page loads only when it's opened */
const ComponentsPage = lazy(() => import("@/pages/Components"));
/** ShelfGuard, the Trade promotions (CPG) business area's workspace: its own route, loaded when it's opened */
const ShelfGuardPage = lazy(() => import("@/pages/ShelfGuard"));

/** Where to go after signing in, when the sign-in screen was in the way of a page (kept for this tab only) */
const NEXT_KEY = "roizor-next";
const isShelfGuard = (path: string) => path === "/shelfguard" || path.startsWith("/shelfguard/");

export default function App() {
  const path = usePathname().replace(/\/+$/, "") || "/";
  const session = useSession();
  const { spec } = useUseCase();
  // The Studio needs someone signed in, and a use case: without one, the start screen (/new) sets one up.
  // /login is only for signing in. ShelfGuard needs only someone signed in
  const next = (() => {
    try {
      return sessionStorage.getItem(NEXT_KEY);
    } catch {
      return null;
    }
  })();
  const to =
    !session && path !== "/login" && path !== "/components"
      ? "/login"
      : session && path === "/login"
        ? next ?? "/"
        : session && path === "/" && !spec
          ? "/new"
          : null;
  useEffect(() => {
    if (!to) return;
    try {
      if (to === "/login" && isShelfGuard(path)) sessionStorage.setItem(NEXT_KEY, path);
      else if (session) sessionStorage.removeItem(NEXT_KEY);
    } catch {
      /* storage blocked: you land on the Studio instead */
    }
    navigate(to, { replace: true });
  }, [to, path, session]);

  if (path === "/components")
    return (
      <Suspense fallback={null}>
        <ComponentsPage />
      </Suspense>
    );
  if (!session) return <LoginPage />;
  if (path === "/login" || to) return null;
  if (isShelfGuard(path))
    return (
      <Suspense fallback={null}>
        <ShelfGuardPage path={path} />
      </Suspense>
    );
  return path === "/new" ? <OnboardingPage /> : <StudioPage />;
}
