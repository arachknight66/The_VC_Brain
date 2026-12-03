"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { BrandMark } from "../../features/workspace/brand-mark";
import { OnboardingWizard } from "../../features/workspace/onboarding-wizard";

export function OnboardingPageClient({ userEmail }: { userEmail: string }) {
  const router = useRouter();

  return (
    <main className="onboarding-shell">
      <header className="onboarding-topbar">
        <Link href="/" className="onboarding-brand">
          <BrandMark size={24} />
          <span>The VC Brain</span>
        </Link>
        <Link href="/" className="secondary-button">
          <ArrowLeft size={16} strokeWidth={1.5} />
          <span>Back to workspace</span>
        </Link>
      </header>

      <div className="onboarding-content">
        <OnboardingWizard
          userEmail={userEmail}
          enableLaunchStep
          onCreated={(payload, options) => {
            const params = new URLSearchParams({ organizationId: payload.organization.id });
            if (options?.openIntake) params.set("intake", "1");
            router.push(`/?${params.toString()}`);
          }}
        />
      </div>
    </main>
  );
}
