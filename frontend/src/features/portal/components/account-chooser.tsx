"use client";

import Link from "next/link";
import { Icon, type IconName } from "@/lib/icons";
import { PortalFrame } from "./portal-frame";

const OPTIONS: {
	href: string;
	title: string;
	body: string;
	action: string;
	icon: IconName;
	customer: boolean;
}[] = [
	{
		href: "/workspace",
		title: "Tài khoản quản trị",
		body: "Quản lý hội thoại, khách hàng, sản phẩm và chính sách trong workspace.",
		action: "Vào trang quản trị",
		icon: "workspace",
		customer: false,
	},
	{
		href: "/customer/login",
		title: "Tài khoản khách hàng",
		body: "Đăng nhập bằng tên và kênh liên hệ để bắt đầu phiên tư vấn riêng.",
		action: "Đăng nhập khách hàng",
		icon: "user",
		customer: true,
	},
];

export function AccountChooser() {
	return (
		<PortalFrame
			title="Chọn tài khoản để tiếp tục"
			subtitle="Hai không gian làm việc độc lập cho đội ngũ và khách hàng."
			footnote={
				<p className="sub portal-foot">
					Bản demo · Không xác thực tài khoản hoặc gửi dữ liệu ra ngoài.
				</p>
			}
		>
			<div className="account-options">
				{OPTIONS.map((option) => (
					<article
						key={option.href}
						className={option.customer ? "account-option customer" : "account-option"}
						onPointerMove={(e) => {
							const r = e.currentTarget.getBoundingClientRect();
							e.currentTarget.style.setProperty("--mx", `${e.clientX - r.left}px`);
							e.currentTarget.style.setProperty("--my", `${e.clientY - r.top}px`);
						}}
					>
						<div className="account-icon">
							<Icon name={option.icon} />
						</div>
						<h2>{option.title}</h2>
						<p>{option.body}</p>
						<Link href={option.href} className={option.customer ? "btn" : "btn primary"}>
							{option.action}
							<Icon name="arrow" />
						</Link>
					</article>
				))}
			</div>
		</PortalFrame>
	);
}
