'use client'

import React from 'react'
import {
  Plus,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Sparkles,
  BadgeCheck,
  PhoneOff,
  Calendar,
  MessageSquare,
  Check,
  CheckCircle2,
  ChevronDown,
  X,
  Moon,
  Download,
  Pencil,
  FileEdit,
  Siren,
  Lock,
  LockOpen,
  ChevronRight,
  AlertCircle,
  HeartPulse,
  Scale,
  History,
  BookOpen,
  Smartphone,
  Globe,
  Sun,
  LogOut,
  Mail,
  Mic,
  MicOff,
  ExternalLink,
  User,
  UserCheck,
  Brain,
  RefreshCw,
  Send,
  Leaf,
  Flower2,
  Star,
  Ruler,
  Languages,
  SlidersHorizontal,
  ShieldCheck,
  Pause,
  Play,
  Volume2,
  VolumeX,
  Eye,
  EyeOff,
  ShieldAlert,
  Wrench,
  Clock,
  Home,
  LayoutDashboard,
  type LucideIcon,
} from 'lucide-react'

const ICON_MAP: Record<string, LucideIcon> = {
  add: Plus,
  arrow_back: ArrowLeft,
  arrow_forward: ArrowRight,
  arrow_upward: ArrowUp,
  auto_awesome: Sparkles,
  sparkles: Sparkles,
  auto_stories: BookOpen,
  badge: BadgeCheck,
  calendar_today: Calendar,
  call_end: PhoneOff,
  chat: MessageSquare,
  chat_bubble: MessageSquare,
  check: Check,
  check_circle: CheckCircle2,
  close: X,
  dark_mode: Moon,
  download: Download,
  edit: Pencil,
  edit_note: FileEdit,
  emergency: Siren,
  error: AlertCircle,
  expand_more: ChevronDown,
  gavel: Scale,
  healing: HeartPulse,
  history_edu: History,
  home: Home,
  dashboard: LayoutDashboard,
  install_mobile: Smartphone,
  language: Globe,
  library_books: BookOpen,
  light_mode: Sun,
  lock: Lock,
  lock_open: LockOpen,
  lock_open_right: LockOpen,
  chevron_right: ChevronRight,
  forum: MessageSquare,
  record_voice_over: Mic,
  history: History,
  lock_clock: Clock,
  lock_person: ShieldAlert,
  logout: LogOut,
  visibility: Eye,
  visibility_off: EyeOff,
  mail: Mail,
  mic: Mic,
  mic_off: MicOff,
  open_in_new: ExternalLink,
  pause: Pause,
  person: User,
  person_check: UserCheck,
  play_arrow: Play,
  psychology: Brain,
  refresh: RefreshCw,
  schedule: Clock,
  self_improvement: Flower2,
  send: Send,
  shield: ShieldAlert,
  spa: Leaf,
  star: Star,
  straighten: Ruler,
  sync: RefreshCw,
  translate: Languages,
  tune: SlidersHorizontal,
  verified: BadgeCheck,
  verified_user: ShieldCheck,
  volume_off: VolumeX,
  volume_up: Volume2,
  build: Wrench,
  construction: Wrench,
  block: ShieldAlert,
  gpp_bad: ShieldAlert,
  sentiment_dissatisfied: AlertCircle,
  sentiment_satisfied: CheckCircle2,
  warning: AlertCircle,
}

export interface AppIconProps {
  name: string
  className?: string
  size?: number
  strokeWidth?: number
  filled?: boolean
  style?: React.CSSProperties
}

export function AppIcon({
  name,
  className = '',
  size = 18,
  strokeWidth = 1.9,
  filled = false,
  style,
}: AppIconProps) {
  const IconComp = ICON_MAP[name.trim()] || Sparkles
  return (
    <IconComp
      size={size}
      strokeWidth={strokeWidth}
      fill={filled ? 'currentColor' : 'none'}
      className={`shrink-0 ${className}`}
      style={style}
      aria-hidden="true"
    />
  )
}

export default AppIcon
