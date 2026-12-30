import { redirect } from "next/navigation";
import ProductWorkspace from "./product-workspace";
import { getAppUser } from "./app-auth";
import { authErrorMessage } from "./auth-errors";
import { LandingPage } from "../features/landing/landing-page";

export const dynamic = "force-dynamic";

export default async function Page({
  searchParams,
}: {
  searchParams?: Promise<{ auth_error?: string; organizationId?: string; company?: string; view?: string; section?: string }>;
}) {
  const user = await getAppUser();
  const params = (await searchParams) ?? {};

  if (user) {
    return <ProductWorkspace currentUser={user} />;
  }

  // Links into the workspace (a shared company, a Slack alert) ask for sign-in
  // and then continue to the same place instead of dropping it.
  const workspaceLink = params.organizationId || params.company || params.view;
  if (workspaceLink || params.auth_error) {
    const login = new URLSearchParams();
    if (workspaceLink) {
      const target = new URLSearchParams();
      for (const key of ["organizationId", "company", "view", "section"] as const) {
        const value = params[key];
        if (typeof value === "string" && value) target.set(key, value);
      }
      login.set("return_to", `/?${target.toString()}`);
    }
    if (params.auth_error && authErrorMessage(params.auth_error)) login.set("auth_error", params.auth_error);
    redirect(`/login?${login.toString()}`);
  }

  return <LandingPage />;
}
