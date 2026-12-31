"use client";

import { useRouter } from "next/navigation";
import { SiteHeader } from "../../features/system/site-chrome";
import { OnboardingWizard } from "../../features/workspace/onboarding-wizard";

export function OnboardingPageClient({ userEmail }: { userEmail: string }) {
  const router = useRouter();

  return (
    <div className="site-page">
      <SiteHeader actions={<>
        <button type="button" className="secondary-button" onClick={() => router.push("/")}>Cancel</button>
        <form action="/api/auth/logout" method="post">
          <button type="submit" className="secondary-button">Sign out</button>
        </form>
      </>} />
      <main className="site-wrap" style={{ paddingBlock: "var(--space-12)" }}>
        <OnboardingWizard
          userEmail={userEmail}
          enableLaunchStep
          onCreated={(payload, options) => {
            const params = new URLSearchParams({ organizationId: payload.organization.id });
            if (options?.openIntake) params.set("intake", "1");
            router.push(`/?${params.toString()}`);
          }}
        />
      </main>
    </div>
  );
}
