"use client";

import { useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { LOGIN_CHANNELS } from "../channels";
import { saveCustomerSession, validateCustomerLogin } from "../session";
import type { CustomerChannel } from "../types";
import { PortalFrame } from "./portal-frame";

const REQUIRED = <span style={{ color: "var(--red)" }}>*</span>;

export function CustomerLogin() {
	const router = useRouter();
	const nameRef = useRef<HTMLInputElement>(null);
	const identityRef = useRef<HTMLInputElement>(null);
	const [channel, setChannel] = useState<CustomerChannel | null>(null);
	const [name, setName] = useState("");
	const [identity, setIdentity] = useState("");
	const [error, setError] = useState("");

	const selected = LOGIN_CHANNELS.find((item) => item.id === channel);

	const chooseChannel = (next: CustomerChannel) => {
		setChannel(next);
		setIdentity("");
		setError("");
		window.setTimeout(() => identityRef.current?.focus(), 0);
	};

	const submit = (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		const message = validateCustomerLogin({ channel, name, identity });
		if (message) {
			setError(message);
			if (!name.trim()) nameRef.current?.focus();
			else identityRef.current?.focus();
			return;
		}
		if (!channel) return;
		saveCustomerSession({
			name: name.trim(),
			channel,
			identity: identity.trim(),
		});
		router.push("/customer");
	};

	return (
		<PortalFrame
			title="Đăng nhập để được tư vấn"
			subtitle="Chọn kênh bạn đang sử dụng và nhập đúng thông tin định danh."
			footnote={
				<>
					<Link href="/" className="login-back">
						← Quay lại chọn tài khoản
					</Link>
					<p className="sub portal-foot" style={{ marginTop: 8 }}>
						Thông tin chỉ được dùng để nhận diện bạn với trợ lý trong phiên
						trình duyệt này.
					</p>
				</>
			}
		>
			<form className="login-form" onSubmit={submit} noValidate>
				<p
					className="field-label"
					id="login-channel-label"
					style={{ display: "block", marginBottom: 9 }}
				>
					Kênh liên hệ {REQUIRED}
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
								className={pressed ? "login-channel selected" : "login-channel"}
								data-login-channel={item.id}
								aria-pressed={pressed}
								onClick={() => chooseChannel(item.id)}
							>
								<span className="platform-mark">{item.mark}</span>
								{item.label}
							</button>
						);
					})}
				</div>
				<div className="field">
					<label htmlFor="customer-login-name">Họ và tên {REQUIRED}</label>
					<input
						ref={nameRef}
						id="customer-login-name"
						type="text"
						autoComplete="name"
						required
						placeholder="Nhập tên của bạn"
						value={name}
						onChange={(event) => setName(event.target.value)}
					/>
				</div>
				<div className="field">
					<label htmlFor="customer-login-id">
						{selected?.identityLabel ?? "Thông tin định danh"} {REQUIRED}
					</label>
					<input
						ref={identityRef}
						id="customer-login-id"
						type={selected?.inputType ?? "text"}
						autoComplete={selected?.autoComplete ?? "off"}
						required
						disabled={!selected}
						placeholder={
							selected?.identityPlaceholder ?? "Chọn kênh ở trên trước"
						}
						value={identity}
						onChange={(event) => setIdentity(event.target.value)}
					/>
				</div>
				<div className="login-error" role="alert">
					{error}
				</div>
				<button className="btn primary" type="submit">
					Đăng nhập &amp; tiếp tục
				</button>
			</form>
		</PortalFrame>
	);
}
