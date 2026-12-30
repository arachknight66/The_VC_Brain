import { redirect } from "next/navigation";
import { getAppUser } from "../app-auth";
import { OnboardingPageClient } from "./onboarding-page-client";

export const dynamic = "force-dynamic";
export const metadata = { title: "Create a workspace" };

export default async function OnboardingPage() {
  const user = await getAppUser();
  if (!user) {
    redirect("/login?mode=signup&return_to=%2Fonboarding");
  }
  return <OnboardingPageClient userEmail={user.email} />;
}
