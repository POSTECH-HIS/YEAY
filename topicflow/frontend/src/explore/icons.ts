// Explorer icon vocabulary -> local lucide-react icons (pinned dependency, tree-shaken; no network at runtime).
// The ids must match backend/app/explore/schemas.py ICONS (tested).

import {
  Book, Briefcase, Cake, Calendar, Camera, Coffee, CookingPot, Ear, Film, Flame, Footprints, Gamepad2, GraduationCap,
  Hand, Heart, HeartHandshake, HelpCircle, Laugh, Lightbulb, Link, MapPin, MessageCircle, MessageCircleQuestion,
  Moon, Mountain, Music, PauseCircle, Pizza, Plane, RefreshCw, ArrowRight, ArrowRightLeft, Share2, Shield,
  ShoppingBag, Smile, Sparkles, Sun, ThumbsUp, User, Users, Utensils, Waves, Wrench, Dog,
  Eye, Handshake, FlaskConical, FileText, Presentation, ChartColumn, TriangleAlert, Bot, Stethoscope,
  type LucideIcon,
} from 'lucide-react'

export const ICON_COMPONENTS: Record<string, LucideIcon> = {
  question: MessageCircleQuestion,
  speech: MessageCircle,
  listen: Ear,
  empathy: Heart,
  support: HeartHandshake,
  smile: Smile,
  laugh: Laugh,
  thumbs_up: ThumbsUp,
  share: Share2,
  connect: Link,
  people: Users,
  person: User,
  transition: ArrowRightLeft,
  next: ArrowRight,
  clarify: HelpCircle,
  repair: Wrench,
  refresh: RefreshCw,
  boundary: Shield,
  pause: PauseCircle,
  idea: Lightbulb,
  plan: Calendar,
  sparkle: Sparkles,
  food: Utensils,
  pasta: Pizza,
  spicy: Flame,
  dessert: Cake,
  cafe: Coffee,
  cooking: CookingPot,
  running: Footprints,
  travel: Plane,
  place: MapPin,
  sea: Waves,
  mountain: Mountain,
  sun: Sun,
  night: Moon,
  work: Briefcase,
  study: GraduationCap,
  book: Book,
  music: Music,
  movie: Film,
  photo: Camera,
  game: Gamepad2,
  pet: Dog,
  shopping: ShoppingBag,
  calendar: Calendar,
  interest: Eye,
  collaborate: Handshake,
  research: FlaskConical,
  paper: FileText,
  presentation: Presentation,
  data: ChartColumn,
  concern: TriangleAlert,
  robot: Bot,
  medical: Stethoscope,
}

// Icon used for a pictorial speech bubble kind
export const BUBBLE_ICON: Record<string, LucideIcon> = {
  question: MessageCircleQuestion,
  statement: MessageCircle,
  empathy: Heart,
  share: Share2,
  suggestion: Lightbulb,
  pause: Hand,
}

export function iconFor(id: string): LucideIcon {
  return ICON_COMPONENTS[id] ?? HelpCircle
}
