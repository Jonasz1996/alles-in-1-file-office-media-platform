import type { Translation } from "../types";
import type nl from "./auth.nl";

const en: Translation<typeof nl> = {
  title: "Log in",
  setupTitle: "Welcome",
  codeTitle: "Enter code",
  setupIntro: "Create the first account; it becomes the administrator.",
  setupCode: "Setup code",
  setupCodeHint:
    "The one-time code shown at the end of the installation, or in the app log (docker compose logs platform).",
  codeIntro: "Two-factor authentication is on for {email}.",
  email: "Email address",
  name: "Name",
  password: "Password",
  showPassword: "Show password",
  passwordHint: "At least {min} characters.",
  code: "Code from your authenticator app",
  codeHint: "Lost your phone? Use one of your recovery codes.",
  submit: "Log in",
  createAccount: "Create account",
  back: "Back",
  cantLogIn: "Forgot your password or can't log in?",
  locked: "Too many wrong codes. Try again {when}.",
  lockedOver: "You can try again now.",
  sso: {
    or: "or",
    with: "Sign in with {label}",
    sso_failed: "Signing in through the provider failed. Try again or sign in with your password.",
    sso_unknown: "There is no account here for that provider account. Ask the admin for one.",
    sso_email: "The provider gave no verified email address, so the platform cannot find your account.",
    sso_group: "Your account at the provider may not sign in here (not in the right group).",
    sso_disabled: "This account is blocked.",
    sso_expired: "Signing in took too long or started in another window. Try again.",
    sso_off: "Signing in through the provider is off.",
    sso_not_linked:
      "An account with this email address already exists. Sign in with your password and link the provider under Account.",
  },
  offlineTitle: "No connection to the server",
  offlineText: "Check your connection. We will try again as soon as you are back online.",
};

export default en;
