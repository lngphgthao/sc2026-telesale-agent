import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

const COMPONENTS: Components = {
	a: ({ node: _node, ...props }) => (
		<a {...props} target="_blank" rel="noopener noreferrer" />
	),
	table: ({ node: _node, ...props }) => (
		<div className="chat-md-table">
			<table {...props} />
		</div>
	),
};

/** Câu trả lời của agent (markdown) hiển thị gọn trong bong bóng chat; màu kế thừa từ bong bóng. */
export function MessageMarkdown({
	text,
	className = "",
}: {
	text: string;
	className?: string;
}) {
	return (
		<div className={`chat-md ${className}`}>
			<ReactMarkdown remarkPlugins={[remarkGfm]} components={COMPONENTS}>
				{text}
			</ReactMarkdown>
		</div>
	);
}
