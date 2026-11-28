export const LOGIN_CUSTOMER_CHANNELS = ["Facebook", "Zalo", "Phone"] as const;
export const CUSTOMER_CHANNELS = [
	...LOGIN_CUSTOMER_CHANNELS,
	"Guest",
] as const;

export type LoginCustomerChannel = (typeof LOGIN_CUSTOMER_CHANNELS)[number];
export type CustomerChannel = (typeof CUSTOMER_CHANNELS)[number];

/** Phiên khách trên trình duyệt. Định danh chỉ để gửi kèm yêu cầu chat, không hiển thị lại. */
export type CustomerSession = {
	name: string;
	channel: CustomerChannel;
	identity: string;
};
