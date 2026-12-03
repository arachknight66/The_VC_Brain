import ProductWorkspace from "./product-workspace";
import { getAppUser } from "./app-auth";
import { microsoftOAuthConfigured } from "./microsoft-auth";
import { LandingPage } from "../features/landing/landing-page";

export const dynamic = "force-dynamic";

const loginHref = "/api/auth/google/start?return_to=%2F";
const microsoftLoginHref = "/api/auth/microsoft/start?return_to=%2F";

export default async function Page({
  searchParams,
}: {
  searchParams?: Promise<{ auth_error?: string }>;
}) {
  const user = await getAppUser();
  const authError = (await searchParams)?.auth_error;

  if (user) {
    return <ProductWorkspace currentUser={user} />;
  }

  return (
    <LandingPage
      googleHref={loginHref}
      microsoftHref={microsoftLoginHref}
      microsoftEnabled={microsoftOAuthConfigured()}
      authError={authError}
    />
  );
}
