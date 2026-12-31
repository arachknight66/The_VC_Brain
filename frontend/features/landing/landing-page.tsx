import Image from "next/image";
import Link from "next/link";
import { SiteFooter, SiteHeader } from "../system/site-chrome";
import { ClaimSpecimen } from "./claim-specimen";
import { FAQ_ITEMS, PRICING_TIERS } from "./landing-data";
import workspaceImage from "./workspace.png";
import styles from "./landing-page.module.css";

const signUp = "/login?mode=signup";

const STATEMENTS = [
  { who: "The founder says", what: "“Payback reaches 14 months.”", rule: "An assertion. It stays marked as one until something else supports it." },
  { who: "The source shows", what: "A registry entry listing 42 sites.", rule: "An observation, kept with its excerpt, its address and the date it was read." },
  { who: "The model infers", what: "Growth probably depends on two utilities.", rule: "A hypothesis, labelled with the model’s own confidence, which is not evidence." },
  { who: "The partners decide", what: "Continue diligence.", rule: "A judgement with a name, a reason and a date. It can’t be edited afterwards." },
];

const SAFEGUARDS = [
  { title: "Your workspace is separate", body: "The database itself refuses reads across organizations, on every table that holds your research." },
  { title: "AI is off until you turn it on", body: "An administrator sets daily and monthly limits. Work stops at the limit, and the record waits for you." },
  { title: "You can leave with everything", body: "Export the whole workspace as a ZIP, or delete it, with seven days to change your mind." },
];

export function LandingPage() {
  return (
    <div className={`site-page landing-shell ${styles.landing}`}>
      <a className="skip-link" href="#main">Skip to content</a>
      <SiteHeader
        nav={<>
          <a href="#how">How it works</a>
          <a href="#privacy">Privacy</a>
          <a href="#pricing">Pricing</a>
          <a href="#questions">Questions</a>
        </>}
        actions={<>
          <Link className="secondary-button" href="/login">Sign in</Link>
          <Link className={`primary-button ${styles.headerCta}`} href={signUp}>Start a workspace</Link>
        </>}
      />
      <main id="main">
        <section className={`site-wrap ${styles.hero}`}>
          <h1>Venture diligence where every claim keeps its source</h1>
          <div className={styles.heroSide}>
            <p>Upload a pitch deck. The VC Brain lists what the founder claims, checks each claim against sources you can open, and shows what nobody has verified yet.</p>
            <div className="status-actions">
              <Link className={`primary-button ${styles.large}`} href={signUp}>Start a workspace</Link>
              <span className={styles.aside}>Free, and no card needed.</span>
            </div>
          </div>
        </section>
        <section className="site-wrap" aria-label="An example claim check">
          <ClaimSpecimen />
        </section>

        <section className={`site-wrap ${styles.section}`} id="how">
          <h2>Four kinds of statement, never mixed up</h2>
          <p className={styles.sectionLede}>Most bad diligence is a guess that got written down as a fact. Every line in a company record says which kind it is.</p>
          <dl className={styles.statements}>
            {STATEMENTS.map((item) => (
              <div key={item.who}>
                <dt>{item.who}</dt>
                <dd className={styles.example}>{item.what}</dd>
                <dd>{item.rule}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className={styles.band}>
          <div className="site-wrap">
            <h2>One record per company, shared by the whole team</h2>
            <p className={styles.sectionLede}>Claims, notes, tasks, ratings and partner decisions stay together, from the first signal to the committee vote.</p>
            <Image className={styles.shot} src={workspaceImage} alt="A company record in The VC Brain, with the company list on the left and the claims from its deck on the right" sizes="(max-width: 1200px) 100vw, 1136px" placeholder="blur" />
            <p className={styles.caption}>The product, showing invented companies.</p>
          </div>
        </section>

        <section className={`site-wrap ${styles.section} ${styles.split}`} id="privacy">
          <h2>Built for material you can’t afford to leak</h2>
          <div className={styles.safeguards}>
            {SAFEGUARDS.map((item) => <div key={item.title}><h3>{item.title}</h3><p>{item.body}</p></div>)}
            <p><Link className="text-button" href="/legal/subprocessors">See every company that processes data for us</Link></p>
          </div>
        </section>

        <section className={`site-wrap ${styles.section}`} id="pricing">
          <h2>Pricing</h2>
          <p className={styles.sectionLede}>Only the free plan is open during the preview. Paid plans take requests, and nobody is charged yet.</p>
          <div className="table-scroll">
            <table className={`plain-table ${styles.pricing}`}>
              <thead><tr><th scope="col">Plan</th><th scope="col">Price</th><th scope="col">Seats</th><th scope="col">Evaluations a month</th><th scope="col">Deck storage</th><th scope="col">AI limit a month</th><td /></tr></thead>
              <tbody>
                {PRICING_TIERS.map((tier) => (
                  <tr key={tier.id}>
                    <th scope="row">{tier.name}<small>{tier.tagline}</small></th>
                    <td data-label="Price"><span><strong>{tier.price}</strong><small>{tier.priceNote}</small></span></td>
                    <td data-label="Seats">{tier.seats}</td>
                    <td data-label="Evaluations a month">{tier.evaluations}</td>
                    <td data-label="Deck storage">{tier.storage}</td>
                    <td data-label="AI limit a month">{tier.aiCap}</td>
                    <td><Link className={tier.id === "free" ? "primary-button" : "secondary-button"} href={tier.id === "free" ? signUp : `${signUp}&plan=${tier.id}`}>{tier.ctaLabel}</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className={`site-wrap ${styles.section} ${styles.split}`} id="questions">
          <h2>Questions</h2>
          <div className={styles.faq}>
            {FAQ_ITEMS.map((item) => <details key={item.q}><summary>{item.q}</summary><p>{item.a}</p></details>)}
          </div>
        </section>

        <section className={styles.close}>
          <div className="site-wrap">
            <h2>Try it on the next deck you receive</h2>
            <Link className={`primary-button ${styles.large}`} href={signUp}>Start a workspace</Link>
          </div>
        </section>
      </main>
      <SiteFooter />
    </div>
  );
}
