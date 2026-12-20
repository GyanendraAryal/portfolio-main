import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import usePortfolioProfile from "../context/usePortfolioProfile";

const NAV_LINKS = [
  { name: "Home", path: "/" },
  { name: "Services", path: "/service" },
  { name: "Work", path: "/work" },
  { name: "Resume", path: "/resume" },
  { name: "Contact", path: "/contact" },
];

const SocialIcon = ({ name }) => (
  <svg
    width="18"
    height="18"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.8"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    {name === "github" ? (
      <>
        <path d="M9 19c-5 1.5-5-2.5-7-3" />
        <path d="M15 22v-3.87a3.37 3.37 0 0 0-.94-2.61c3.14-.35 6.44-1.54 6.44-7A5.44 5.44 0 0 0 19 4.77 5.07 5.07 0 0 0 18.91 1S17.73.65 15 2.48a13.38 13.38 0 0 0-7 0C5.27.65 4.09 1 4.09 1A5.07 5.07 0 0 0 4 4.77a5.44 5.44 0 0 0-1.5 3.78c0 5.42 3.3 6.61 6.44 7A3.37 3.37 0 0 0 8 18.13V22" />
      </>
    ) : name === "linkedin" ? (
      <>
        <rect x="3" y="3" width="18" height="18" rx="2" />
        <path d="M8 10v7" />
        <path d="M8 7h.01" />
        <path d="M12 17v-4a2 2 0 0 1 4 0v4" />
        <path d="M12 10v7" />
      </>
    ) : (
      <>
        <rect x="3" y="3" width="18" height="18" rx="5" />
        <circle cx="12" cy="12" r="4" />
        <circle cx="17.5" cy="6.5" r="1" />
      </>
    )}
  </svg>
);

const SOCIAL_ITEMS = [
  {
    label: "GitHub",
    urlKey: "github_url",
    icon: "github",
  },
  {
    label: "LinkedIn",
    urlKey: "linkedin_url",
    icon: "linkedin",
  },
  {
    label: "Instagram",
    urlKey: "instagram_url",
    icon: "instagram",
  },
];

export default function Footer() {
  const { profile, status, error } = usePortfolioProfile();
  const socialLinks = SOCIAL_ITEMS.map(({ urlKey, ...social }) => ({
    ...social,
    href: profile?.[urlKey],
  })).filter((social) => social.href);

  return (
    <footer className="bg-[#0a0a0c] mt-12 border-t border-white/6">
      <div className="section-container !pt-10 !pb-20 lg:!pb-10">
        <div className="grid gap-y-10 gap-x-16 sm:grid-cols-[minmax(0,1fr)_auto] sm:gap-x-20 lg:gap-x-24">
          {/* Brand */}
          <div>
            <Link
              to="/"
              onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
              className="inline-flex items-center gap-0.5 mb-4 min-h-[1.5rem]"
            >
              <span className="text-lg font-bold text-white tracking-tight">
                {profile?.display_name}
              </span>
              <span className="text-orange-500 text-xl font-extrabold">.</span>
            </Link>
            <p className="text-sm text-zinc-300 leading-relaxed max-w-[38rem] text-pretty">
              {status === "loading" ? (
                <span
                  className="block h-10 animate-pulse rounded bg-white/5"
                  aria-label="Loading profile"
                />
              ) : status === "error" ? (
                error
              ) : (
                profile?.footer_summary
              )}
            </p>
          </div>

          {/* Connect */}
          <div>
            <p className="text-[0.6875rem] font-semibold tracking-widest uppercase text-zinc-400 mb-4">
              Connect
            </p>
            <div className="flex items-center gap-2 mb-4">
              {socialLinks.map(({ label, href, icon }) => (
                <a
                  key={label}
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`${label} profile`}
                  className="w-9 h-9 flex items-center justify-center rounded-lg border border-white/8 text-zinc-400 hover:text-white hover:border-orange-500/40 hover:bg-orange-500/8 transition-all duration-200 focus-visible:outline-2 focus-visible:outline-orange-400 focus-visible:outline-offset-2"
                >
                  <SocialIcon name={icon} />
                </a>
              ))}
            </div>
            <p className="text-sm text-zinc-300 leading-relaxed">
              Have a project in mind? Let&apos;s talk.
            </p>
            <Link to="/contact" className="btn-primary mt-4">
              Contact me <ArrowRight size={16} aria-hidden="true" />
            </Link>
          </div>
        </div>

        {/* Bottom bar */}
        <div className="mt-8 pt-6 border-t border-white/6 flex flex-col sm:flex-row items-center justify-center gap-3">
          <p className="text-center text-xs text-zinc-500">
            © {new Date().getFullYear()} {profile?.display_name}. All rights
            reserved.
          </p>
          
        </div>
      </div>
    </footer>
  );
}
