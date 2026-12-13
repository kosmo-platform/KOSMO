import type { ImgHTMLAttributes } from "react";
import { Cpu } from "lucide-react";
import type { ProviderKey } from "@/lib/types";
import chatgptIcon from "@/icons/chatgpt.png";
import claudeIcon from "@/icons/claude.png";
import deepseekIcon from "@/icons/deepseek.png";
import geminiIcon from "@/icons/gemini.jpg";

export function OpenAIIcon({
  className = "h-4 w-4",
  ...props
}: ImgHTMLAttributes<HTMLImageElement>) {
  return (
    <img
      src={chatgptIcon}
      alt="OpenAI"
      className={`object-contain inline-block shrink-0 rounded-xs ${className}`}
      {...props}
    />
  );
}

export function AnthropicIcon({
  className = "h-4 w-4",
  ...props
}: ImgHTMLAttributes<HTMLImageElement>) {
  return (
    <img
      src={claudeIcon}
      alt="Anthropic"
      className={`object-contain inline-block shrink-0 rounded-xs ${className}`}
      {...props}
    />
  );
}

export function GoogleIcon({
  className = "h-4 w-4",
  ...props
}: ImgHTMLAttributes<HTMLImageElement>) {
  return (
    <img
      src={geminiIcon}
      alt="Google Gemini"
      className={`object-contain inline-block shrink-0 rounded-xs ${className}`}
      {...props}
    />
  );
}

export function DeepSeekIcon({
  className = "h-4 w-4",
  ...props
}: ImgHTMLAttributes<HTMLImageElement>) {
  return (
    <img
      src={deepseekIcon}
      alt="DeepSeek"
      className={`object-contain inline-block shrink-0 rounded-xs ${className}`}
      {...props}
    />
  );
}

export function ProviderIcon({
  provider,
  className = "h-4 w-4",
}: {
  provider: ProviderKey | string | undefined | null;
  className?: string;
}) {
  switch (provider) {
    case "openai":
      return <OpenAIIcon className={className} />;
    case "anthropic":
      return <AnthropicIcon className={className} />;
    case "google":
      return <GoogleIcon className={className} />;
    case "deepseek":
      return <DeepSeekIcon className={className} />;
    default:
      return provider ? <Cpu className={`text-muted-foreground ${className}`} /> : null;
  }
}
