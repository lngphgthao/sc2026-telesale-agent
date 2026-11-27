"use client";

import { useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useI18n } from "@/lib/i18n/provider";
import { LOGIN_CHANNELS } from "../channels";
import {
	ensureGuestSession,
	saveCustomerSession,
	validateCustomerLogin,
	type LoginError,
} from "../session";
import type { LoginCustomerChannel } from "../types";
import { PortalFrame } from "./portal-frame";

const REQUIRED = <span style={{ color: "var(--red-ink)" }}>*</span>;

async function checkKnownCustomer(
	channel: LoginCustomerChannel,
	identity: string,
): Promise<"found" | "unknown" | "unavailable"> {
	try {
		const response = await fetch("/api/customers/lookup", {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ channel, identity }),
		});
		if (!response.ok) return "unavailable";
		const body = (await response.json()) as { found?: boolean };
		return body.found ? "found" : "unknown";
	} catch {
		return "unavailable";
	}
}

export function CustomerLogin({
	initialChannel = null,
}: {
	initialChannel?: LoginCustomerChannel | null;
} = {}) {
	const { t } = useI18n();
	const router = useRouter();
	const nameRef = useRef<HTMLInputElement>(null);
	const identityRef = useRef<HTMLInputElement>(null);
	const [channel, setChannel] = useState<LoginCustomerChannel | null>(initialChannel);
	const [name, setName] = useState("");
	const [identity, setIdentity] = useState("");
	const [error, setError] = useState<LoginError | null>(null);
	const [checking, setChecking] = useState(false);

	const selected = LOGIN_CHANNELS.find((item) => item.id === channel);
	const copy = selected ? t.channels[selected.id] : null;

	const chooseChannel = (next: LoginCustomerChannel) => {
		setChannel(next);
		setIdentity("");
		setError(null);
		window.setTimeout(() => identityRef.current?.focus(), 0);
	};

	const submit = async (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		if (checking) return;
		const problem = validateCustomerLogin({ channel, name, identity });
		if (problem) {
			setError(problem);
			if (!name.trim()) nameRef.current?.focus();
			else identityRef.current?.focus();
			return;
		}
		if (!channel) return;
		// Only an identity the shop already knows may sign in; anyone else continues as a guest.
		setError(null);
		setChecking(true);
		const outcome = await checkKnownCustomer(channel, identity.trim());
		setChecking(false);
		if (outcome !== "found") {
			setError(outcome);
			identityRef.current?.focus();
			return;
		}
		saveCustomerSession({
			name: name.trim(),
			channel,
			identity: identity.trim(),
		});
		router.push("/chat");
	};

	const continueAsGuest = () => {
		ensureGuestSession(t.channels.Guest.label);
		router.push("/chat");
	};

	return (
		<PortalFrame
			title={t.login.title}
			subtitle={t.login.subtitle}
			footnote={
				<div className="login-foot">
					<Link href="/" className="login-back">
						{t.login.back}
					</Link>
					<p className="sub">{t.login.note}</p>
				</div>
			}
		>
			<form className="login-form" onSubmit={submit} noValidate>
				<div className="login-channel-field">
					<p className="field-label" id="login-channel-label">
						{t.login.channel} {REQUIRED}
					</p>
					<div
						className="login-channel-list"
						role="group"
						aria-labelledby="login-channel-label"
					>
						{LOGIN_CHANNELS.map((item) => {
							const pressed = channel === item.id;
							return (
								<button
									key={item.id}
									type="button"
									className={
										pressed ? "login-channel selected" : "login-channel"
									}
									data-login-channel={item.id}
									aria-pressed={pressed}
									onClick={() => chooseChannel(item.id)}
								>
									<span className="platform-mark">{item.mark}</span>
									{t.channels[item.id].label}
								</button>
							);
						})}
					</div>
				</div>
				<div className="field">
					<label htmlFor="customer-login-name">
						{t.login.name} {REQUIRED}
					</label>
					<input
						ref={nameRef}
						id="customer-login-name"
						type="text"
						autoComplete="name"
						required
						placeholder={t.login.namePlaceholder}
						value={name}
						onChange={(event) => setName(event.target.value)}
					/>
				</div>
				<div className="field">
					<label htmlFor="customer-login-id">
						{copy?.identityLabel ?? t.login.identity} {REQUIRED}
					</label>
					<input
						ref={identityRef}
						id="customer-login-id"
						type={selected?.inputType ?? "text"}
						autoComplete={selected?.autoComplete ?? "off"}
						required
						disabled={!selected}
						placeholder={
							copy?.identityPlaceholder ?? t.login.identityPlaceholder
						}
						value={identity}
						onChange={(event) => setIdentity(event.target.value)}
					/>
				</div>
				<div className="login-error" role="alert">
					{error ? t.login.errors[error] : ""}
				</div>
				<button className="btn primary login-submit" type="submit" disabled={checking}>
					{checking ? t.login.checking : t.login.submit}
				</button>
				<button
					type="button"
					className="login-guest-link"
					onClick={continueAsGuest}
				>
					{t.login.guestAction}
				</button>
			</form>
		</PortalFrame>
	);
}
