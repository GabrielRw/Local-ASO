import { Star } from "lucide-react";
import { cn } from "@/lib/utils";

/** ☆ / ★ before a keyword: a favorite is listed first, in every storefront of the app. */
export function FavoriteToggle({
  keyword,
  favorite,
  disabled,
  onToggle,
}: {
  keyword: string;
  favorite: boolean;
  disabled?: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      aria-pressed={favorite}
      aria-label={favorite ? `Remove ${keyword} from favorites` : `Add ${keyword} to favorites`}
      title={
        favorite
          ? "Favorite: listed first, in every storefront. Click to remove"
          : "Add to favorites: list it first, whatever its rank, in every storefront"
      }
      onClick={onToggle}
      className={cn(
        "focus-visible:ring-ring shrink-0 rounded-sm focus-visible:ring-2 focus-visible:outline-none disabled:opacity-50",
        favorite ? "text-amber-500" : "text-muted-foreground/50 hover:text-muted-foreground",
      )}
    >
      <Star className={cn("size-3.5", favorite && "fill-current")} aria-hidden />
    </button>
  );
}
