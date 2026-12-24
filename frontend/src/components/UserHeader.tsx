import { useState } from 'react'
import { observer } from '@legendapp/state/react'
import { useAuthStore, useRouterStore } from '../container/ContainerContext'
import { API_KEYS_ROUTE } from '../domain/router/RouterStore'
import styles from './UserHeader.module.css'

export const UserHeader = observer(function UserHeader() {
  const authStore = useAuthStore()
  const routerStore = useRouterStore()
  const user = authStore.user$.get()
  const [isLoggingOut, setIsLoggingOut] = useState(false)

  const handleLogout = async () => {
    setIsLoggingOut(true)
    try {
      await authStore.logout()
    } finally {
      setIsLoggingOut(false)
    }
  }

  if (!user) return null

  return (
    <div className={styles.userHeader}>
      <span className={styles.userEmail}>{user.email}</span>
      <button type="button" onClick={() => routerStore.navigate(API_KEYS_ROUTE)} className={styles.settingsButton}>
        API keys
      </button>
      <button
        onClick={handleLogout}
        disabled={isLoggingOut}
        className={styles.logoutButton}
      >
        {isLoggingOut ? 'Signing out...' : 'Sign Out'}
      </button>
    </div>
  )
})
