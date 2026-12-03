import { redirect } from "next/navigation";
import { getAppUser } from "../app-auth";
import { OnboardingPageClient } from "./onboarding-page-client";

export const dynamic = "force-dynamic";

export default async function OnboardingPage() {
  const user = await getAppUser();
  if (!user) {
    redirect("/#get-started");
  }
  return <OnboardingPageClient userEmail={user.email} />;
}
